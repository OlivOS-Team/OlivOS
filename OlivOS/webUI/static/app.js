'use strict';

const $ = (id) => document.getElementById(id);
const tokenStorageKey = 'olivos.webui.token';
const pageStorageKey = 'olivos.webui.page';
const pluginTabStorageKey = 'olivos.webui.pluginTab';
const pluginTabIds = ['loaded', 'files', 'market'];
const sidebarStorageKey = 'olivos.webui.sidebarCollapsed';
const logViewStorageKey = 'olivos.webui.logView';
const terminalViewStorageKey = 'olivos.webui.terminalView';
const notificationStorageKey = 'olivos.webui.notifications';
const notificationClearStorageKey = 'olivos.webui.notifications.cleared';
const notificationLimit = 200;
const mobileSidebarQuery = window.matchMedia('(max-width: 800px), (orientation: portrait)');
const performanceNavMobileQuery = window.matchMedia('(max-width: 800px)');
const performanceFactColumnsQuery = window.matchMedia('(max-width: 1030px)');
const reducedMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
let overlayScrollbarAPI = null;

// 统一动效辅助：始终尊重 prefers-reduced-motion 与主题 --motion-scale（如 console 主题为 0）。
const motionTimers = new WeakMap();
const motionCleanupHandlers = new WeakMap();
const segmentedGroups = new WeakSet();
const resizedSegments = new Set();
const segmentedSizes = new WeakMap();
let segmentedResizeObserver = null;
let segmentedFrame = 0;
let lastStatusCards = null;
let pluginTabBootInitialized = false;
let clearingNotifications = false;
let lastMarketChipKeys = new Set();
let expandingMarketFilterGroupId = '';
let lastLogAnimMeta = { viewMode: '', format: '', tailSeq: null, initialized: false };
let lastTerminalAnimMeta = { key: '', viewMode: '', initialized: false, lastLen: 0, lastSig: '' };
let terminalOptionsCloseTimer = 0;
let settingsRawLiveValidateTimer = 0;
const settingsLoggerLevels = [
  [-1, 'TRACE'],
  [0, 'DEBUG'],
  [1, 'NOTE'],
  [2, 'INFO'],
  [3, 'WARN'],
  [4, 'ERROR'],
  [5, 'FATAL'],
];
const settingsLoggerModes = [
  ['console', 'settings_logger_mode_console'],
  ['console_color', 'settings_logger_mode_console_color'],
  ['logfile', 'settings_logger_mode_logfile'],
  ['native', 'settings_logger_mode_native'],
  ['web', 'settings_logger_mode_web'],
];
const settingsTimePattern = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
const settingsHostnameLabelPattern = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;
let settingsAnnounceTimer = 0;
let settingsConfirmResolver = null;
let settingsRedirectTimer = 0;
let settingsRedirectDeadline = 0;
let settingsRestartTargetUrl = '';
const settingsFieldMetaIds = {
  'webui.host': 'settings-meta-webui-host',
  'webui.port': 'settings-meta-webui-port',
  'webui.buffer_limit': 'settings-meta-webui-buffer-limit',
  'webui.plugin_page_cache': 'settings-meta-webui-plugin-page-cache',
  'onebot_post.host': 'settings-meta-onebot-host',
  'onebot_post.port': 'settings-meta-onebot-port',
  'qqguild_webhook.host': 'settings-meta-webhook-host',
  'qqguild_webhook.port': 'settings-meta-webhook-port',
  'qqguild_webhook.xpath': 'settings-meta-webhook-xpath',
  'qqguild_webhook.certdir': 'settings-meta-webhook-certdir',
  'qqguild_webhook.cert': 'settings-meta-webhook-cert',
  'qqguild_webhook.key': 'settings-meta-webhook-key',
  'system.language': 'settings-meta-system-language',
  'system.name': 'settings-meta-system-name',
  'system.save_timeout': 'settings-meta-system-save-timeout',
  'update_check.enable': 'settings-meta-update-check-enable',
  'plugin.enable_auto_restart': 'settings-meta-plugin-enable-auto-restart',
  'plugin.restart_at': 'settings-meta-plugin-restart-at',
  'plugin.restart_interval_minutes': 'settings-meta-plugin-restart-interval-minutes',
  'plugin.restart_gate': 'settings-meta-plugin-restart-gate',
  'plugin.debug': 'settings-meta-plugin-debug',
  'logger.fliter': 'settings-meta-logger-fliter',
  'logger.mode': 'settings-meta-logger-mode',
};
const settingsKeyLabelKeys = {
  'webui.host': 'settings_key_webui_host',
  'webui.port': 'settings_key_webui_port',
  'webui.buffer_limit': 'settings_buffer_limit_label',
  'webui.plugin_page_cache': 'settings_page_cache_label',
  'onebot_post.host': 'settings_key_onebot_host',
  'onebot_post.port': 'settings_key_onebot_port',
  'qqguild_webhook.host': 'settings_key_webhook_host',
  'qqguild_webhook.port': 'settings_key_webhook_port',
  'qqguild_webhook.xpath': 'settings_key_webhook_xpath',
  'qqguild_webhook.certdir': 'settings_key_webhook_certdir',
  'qqguild_webhook.cert': 'settings_key_webhook_cert',
  'qqguild_webhook.key': 'settings_key_webhook_key',
  'system.language': 'settings_system_lang_title',
  'system.name': 'settings_key_system_name',
  'system.save_timeout': 'settings_save_timeout_label',
  'update_check.enable': 'settings_update_check_label',
  'plugin.enable_auto_restart': 'settings_plugin_auto_restart_label',
  'plugin.restart_at': 'settings_restart_at_label',
  'plugin.restart_interval_minutes': 'settings_restart_interval_label',
  'plugin.restart_gate': 'settings_restart_gate_label',
  'plugin.debug': 'settings_key_plugin_debug',
  'logger.fliter': 'settings_key_logger_filter',
  'logger.mode': 'settings_key_logger_mode',
};
const settingsInputIds = {
  'webui.port': 'settings-webui-port',
  'webui.buffer_limit': 'settings-webui-buffer-limit',
  'webui.plugin_page_cache': 'settings-webui-page-cache',
  'onebot_post.host': 'settings-onebot-host',
  'onebot_post.port': 'settings-onebot-port',
  'qqguild_webhook.host': 'settings-webhook-host',
  'qqguild_webhook.port': 'settings-webhook-port',
  'qqguild_webhook.xpath': 'settings-webhook-xpath',
  'qqguild_webhook.certdir': 'settings-webhook-certdir',
  'qqguild_webhook.cert': 'settings-webhook-cert',
  'qqguild_webhook.key': 'settings-webhook-key',
  'system.language': 'settings-system-language',
  'system.name': 'settings-system-name',
  'system.save_timeout': 'settings-save-timeout',
  'update_check.enable': 'settings-update-check-enable',
  'plugin.enable_auto_restart': 'settings-plugin-auto-restart',
  'plugin.restart_interval_minutes': 'settings-restart-interval',
  'plugin.restart_gate': 'settings-plugin-restart-gate',
  'plugin.debug': 'settings-plugin-debug',
};
let opkBatchDragDepth = 0;
const logScrollFrames = new WeakMap();
const logScrollCancels = new WeakMap();

function cancelScrollGlide(container) {
  if (!container) return;
  const frame = logScrollFrames.get(container);
  if (frame) {
    window.cancelAnimationFrame(frame);
    logScrollFrames.delete(container);
  }
  const cleanup = logScrollCancels.get(container);
  if (cleanup) {
    cleanup();
    logScrollCancels.delete(container);
  }
}

function glideScrollToBottom(container, startTop, targetTop, durationMs = 240) {
  cancelScrollGlide(container);
  const ms = document.hidden ? 0 : motionMs(durationMs);
  if (ms === 0 || targetTop <= startTop) {
    container.scrollTop = targetTop;
    return;
  }
  // 突发大量日志时限制单次滑行跨度，既保持柔顺上移又不滞后于最新行。
  const fromTop = Math.max(startTop, targetTop - 160);
  const distance = targetTop - fromTop;
  const startAt = window.performance.now();
  const stopOnUserInput = () => cancelScrollGlide(container);
  const cleanup = () => {
    container.removeEventListener('wheel', stopOnUserInput);
    container.removeEventListener('touchstart', stopOnUserInput);
    container.removeEventListener('pointerdown', stopOnUserInput);
  };
  logScrollCancels.set(container, cleanup);
  container.addEventListener('wheel', stopOnUserInput, { passive: true });
  container.addEventListener('touchstart', stopOnUserInput, { passive: true });
  container.addEventListener('pointerdown', stopOnUserInput, { passive: true });
  container.scrollTop = fromTop;
  const step = (now) => {
    const progress = Math.min(1, Math.max(0, (now - startAt) / ms));
    const eased = 1 - (1 - progress) ** 3;
    container.scrollTop = fromTop + distance * eased;
    if (progress < 1) {
      logScrollFrames.set(container, window.requestAnimationFrame(step));
    } else {
      logScrollFrames.delete(container);
      cleanup();
      logScrollCancels.delete(container);
      container.scrollTop = targetTop;
    }
  };
  logScrollFrames.set(container, window.requestAnimationFrame(step));
}

function motionScale() {
  if (reducedMotionQuery.matches) return 0;
  // 无计算样式引擎的离线 VM 沙箱直接跳过动画等待，保持状态切换同步可测。
  if (typeof getComputedStyle !== 'function' || !document.documentElement) return 0;
  const raw = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--motion-scale'));
  return Number.isFinite(raw) ? Math.max(0, raw) : 1;
}

function motionMs(baseMs) {
  return Math.round(baseMs * motionScale());
}

function cancelMotion(node) {
  if (!node) return;
  const timer = motionTimers.get(node);
  if (timer) {
    window.clearTimeout(timer);
    motionTimers.delete(node);
  }
  const onEnd = motionCleanupHandlers.get(node);
  if (onEnd) {
    node.removeEventListener('animationend', onEnd);
    node.removeEventListener('transitionend', onEnd);
    motionCleanupHandlers.delete(node);
  }
}

function restartMotionClass(node, className, durationMs = 220) {
  if (!node) return;
  const restarting = node.classList.contains(className);
  if (restarting) node.classList.remove(className);
  const ms = motionMs(durationMs);
  if (ms === 0) return;
  // 只有尚未结束的同名动效需要重排才能重新开始。
  if (restarting) void node.offsetWidth;
  node.classList.add(className);
  const existing = motionTimers.get(node);
  if (existing) window.clearTimeout(existing);
  const timer = window.setTimeout(() => {
    node.classList.remove(className);
    if (motionTimers.get(node) === timer) motionTimers.delete(node);
  }, ms + 32);
  motionTimers.set(node, timer);
}

function showWithMotion(node, { enterClass = 'is-entering', closingClass = 'is-closing', durationMs = 200 } = {}) {
  if (!node) return;
  const wasHidden = node.hidden;
  const wasClosing = node.classList.contains(closingClass);
  // 已显示且不在退场时保留现有入场清理定时器，避免重复调用把 enterClass 永久留下。
  if (!wasHidden && !wasClosing) return;
  cancelMotion(node);
  node.classList.remove(closingClass);
  node.hidden = false;
  const ms = motionMs(durationMs);
  if (ms > 0) {
    if (node.classList.contains(enterClass)) {
      node.classList.remove(enterClass);
      void node.offsetWidth;
    }
    node.classList.add(enterClass);
    const timer = window.setTimeout(() => {
      node.classList.remove(enterClass);
      if (motionTimers.get(node) === timer) motionTimers.delete(node);
    }, ms + 32);
    motionTimers.set(node, timer);
  } else {
    node.classList.remove(enterClass);
  }
}

function hideWithMotion(node, {
  enterClass = 'is-entering',
  closingClass = 'is-closing',
  durationMs = 140,
  immediate = false,
  onHidden = null,
} = {}) {
  if (!node) return;
  if (node.hidden && !node.classList.contains(closingClass)) {
    node.classList.remove(enterClass);
    return;
  }
  const ms = immediate || document.hidden ? 0 : motionMs(durationMs);
  if (ms === 0) {
    cancelMotion(node);
    node.classList.remove(enterClass, closingClass);
    node.hidden = true;
    onHidden?.();
    return;
  }
  if (node.classList.contains(closingClass)) return;
  cancelMotion(node);
  node.classList.remove(enterClass);
  node.classList.add(closingClass);
  const finish = () => {
    cancelMotion(node);
    node.classList.remove(closingClass);
    node.hidden = true;
    onHidden?.();
  };
  const onEnd = (event) => {
    if (event.target === node) finish();
  };
  motionCleanupHandlers.set(node, onEnd);
  node.addEventListener('animationend', onEnd);
  const timer = window.setTimeout(finish, ms + 24);
  motionTimers.set(node, timer);
}

function openDialogSmooth(dialog) {
  if (!dialog) return;
  const wasClosing = dialog.classList.contains('is-closing');
  cancelMotion(dialog);
  dialog.classList.remove('is-closing');
  if (wasClosing && dialog.open) {
    restartMotionClass(dialog, 'is-reopening', 240);
    return;
  }
  if (!dialog.open) dialog.showModal();
}

function closeDialogSmooth(dialog, { immediate = false } = {}) {
  if (!dialog) return;
  if (dialog.id === 'plugin-batch-dialog') resetOpkBatchDragState();
  overlayScrollbarAPI?.hide(dialog);
  if (!dialog.open) {
    cancelMotion(dialog);
    dialog.classList.remove('is-closing', 'is-reopening');
    return;
  }
  const ms = immediate || document.hidden ? 0 : motionMs(140);
  if (ms === 0) {
    cancelMotion(dialog);
    dialog.classList.remove('is-closing', 'is-reopening');
    dialog.close();
    return;
  }
  if (dialog.classList.contains('is-closing')) return;
  cancelMotion(dialog);
  dialog.classList.remove('is-reopening');
  dialog.classList.add('is-closing');
  const finish = () => {
    cancelMotion(dialog);
    dialog.classList.remove('is-closing');
    if (dialog.open) dialog.close();
  };
  const onEnd = (event) => {
    if (event.target === dialog) finish();
  };
  motionCleanupHandlers.set(dialog, onEnd);
  dialog.addEventListener('animationend', onEnd);
  const timer = window.setTimeout(finish, ms + 24);
  motionTimers.set(dialog, timer);
}

function updateAnimatedBadge(badge, text, visible, { immediate = false } = {}) {
  if (!badge) return;
  const wasHidden = badge.hidden;
  const wasClosing = badge.classList.contains('is-pop-out');
  const previousText = badge.textContent;
  if (!visible) {
    if (wasHidden && !wasClosing) {
      badge.textContent = '';
      return;
    }
    if (immediate || document.hidden || motionMs(150) === 0) {
      cancelMotion(badge);
      badge.classList.remove('is-pop-in', 'is-pop-out', 'is-bumping');
      badge.hidden = true;
      badge.textContent = '';
      return;
    }
    if (wasClosing) return;
    cancelMotion(badge);
    badge.classList.remove('is-pop-in', 'is-bumping');
    badge.classList.add('is-pop-out');
    const finish = () => {
      cancelMotion(badge);
      badge.classList.remove('is-pop-out');
      badge.hidden = true;
      badge.textContent = '';
    };
    const timer = window.setTimeout(finish, motionMs(150) + 24);
    motionTimers.set(badge, timer);
    return;
  }
  if (!wasHidden && !wasClosing && previousText === text) return;
  cancelMotion(badge);
  badge.classList.remove('is-pop-out');
  badge.textContent = text;
  badge.hidden = false;
  if (wasHidden || wasClosing) {
    badge.classList.remove('is-bumping');
    restartMotionClass(badge, 'is-pop-in', 220);
  } else {
    badge.classList.remove('is-pop-in');
    restartMotionClass(badge, 'is-bumping', 200);
  }
}

function syncSegmentedIndicator(group, { immediate = false } = {}) {
  if (!group) return;
  if (!segmentedGroups.has(group)) {
    segmentedGroups.add(group);
    if (typeof ResizeObserver !== 'undefined') {
      if (!segmentedResizeObserver) {
        segmentedResizeObserver = new ResizeObserver((entries) => {
          for (const entry of entries) {
            const width = Math.round(entry.contentRect.width);
            const prev = segmentedSizes.get(entry.target);
            if (prev === width) continue;
            segmentedSizes.set(entry.target, width);
            if (prev !== undefined && width > 0) resizedSegments.add(entry.target);
          }
          if (!resizedSegments.size || segmentedFrame) return;
          segmentedFrame = window.requestAnimationFrame(() => {
            segmentedFrame = 0;
            for (const item of resizedSegments) {
              if (item.isConnected) syncSegmentedIndicator(item, { immediate: true });
            }
            resizedSegments.clear();
          });
        });
      }
      segmentedResizeObserver.observe(group);
    }
  }
  if (group.closest?.('[hidden]')) return;
  const active = group.querySelector('button.active, button[aria-pressed="true"], button[aria-selected="true"]');
  const canMeasure = active && active.offsetWidth > 0 && group.offsetParent !== null;
  if (!canMeasure) {
    group.classList.remove('has-seg-indicator');
    group.style.setProperty('--seg-opacity', '0');
    return;
  }
  const hadIndicator = group.classList.contains('has-seg-indicator');
  const targetX = active.offsetLeft;
  const targetSx = active.offsetWidth / 100;
  // ResizeObserver 常在切标签/切页面后的下一帧触发并带上 immediate；指标若已指向
  // 新激活项就跳过，否则快照会打断正在进行的滑动过渡，表现为点击后瞬移。
  const prevX = Number.parseFloat(group.style.getPropertyValue('--seg-x'));
  const prevSx = Number.parseFloat(group.style.getPropertyValue('--seg-sx'));
  if (hadIndicator && group.style.getPropertyValue('--seg-opacity') === '1' &&
      Math.abs(prevX - targetX) < 0.5 && Math.abs(prevSx - targetSx) < 0.005) return;
  const snap = immediate || !hadIndicator || motionMs(220) === 0;
  if (snap) group.classList.add('seg-no-anim');
  group.classList.add('has-seg-indicator');
  group.style.setProperty('--seg-x', `${targetX}px`);
  group.style.setProperty('--seg-sx', `${targetSx}`);
  group.style.setProperty('--seg-opacity', '1');
  if (snap) {
    void group.offsetWidth;
    group.classList.remove('seg-no-anim');
  }
}

function syncAllSegmentedIndicators({ immediate = true } = {}) {
  for (const id of [
    'theme-mode-switch',
    'market-view-switch',
    'market-download-mode',
    'performance-window-switch',
    'log-view-switch',
    'log-message-mode',
    'terminal-view-switch',
    'terminal-log-view-switch',
    'settings-mode-switch',
  ]) {
    const node = $(id);
    if (node) syncSegmentedIndicator(node, { immediate });
  }
  const tabs = document.querySelector('.plugin-tabs');
  if (tabs) syncSegmentedIndicator(tabs, { immediate });
  for (const node of document.querySelectorAll('.market-detail-sources .segmented-switch')) {
    syncSegmentedIndicator(node, { immediate });
  }
}

function dismissToast(toast) {
  if (!toast || !toast.isConnected) return;
  const ms = document.hidden ? 0 : motionMs(160);
  if (ms === 0) {
    cancelMotion(toast);
    toast.remove();
    return;
  }
  if (toast.classList.contains('is-leaving')) return;
  cancelMotion(toast);
  toast.classList.add('is-leaving');
  const finish = () => {
    cancelMotion(toast);
    toast.remove();
  };
  const timer = window.setTimeout(finish, ms + 24);
  motionTimers.set(toast, timer);
}

function closeDetailsSmooth(details, { immediate = false } = {}) {
  if (!details || !details.open) return;
  const ms = immediate || document.hidden ? 0 : motionMs(140);
  if (ms === 0) {
    window.clearTimeout(terminalOptionsCloseTimer);
    details.classList.remove('is-closing');
    details.open = false;
    return;
  }
  if (details.classList.contains('is-closing')) return;
  details.classList.add('is-closing');
  window.clearTimeout(terminalOptionsCloseTimer);
  terminalOptionsCloseTimer = window.setTimeout(() => {
    details.classList.remove('is-closing');
    details.open = false;
  }, ms + 24);
}

// 托盘凭证不进入 HTTP URL，读取后立即从浏览器地址/当前历史条目移除。
function takeLoginTicket() {
  const ticket = new URLSearchParams(location.hash.slice(1)).get('login_ticket');
  if (ticket !== null) {
    const cleanUrl = location.pathname + location.search;
    history.replaceState(history.state, '', cleanUrl);
  }
  return ticket;
}
const startupTicket = takeLoginTicket();

function registerServiceWorker() {
  if (!('serviceWorker' in navigator) || !window.isSecureContext) return;
  navigator.serviceWorker.register('/service-worker.js', { scope: '/' }).catch(() => {
    // 安装/离线能力不可用时不影响 WebUI 在线使用。
  });
}

// 插件页沙箱能力，必须与 pageAPI.py 的 PLUGIN_SANDBOX 保持一致 —— CSP 头的 sandbox
// 指令与 iframe 的 sandbox 属性是两套独立机制，浏览器取更严格的那个，漏一处就失效。
// 刻意不含 allow-same-origin（插件页与宿主 WebUI 同源，给了等于取消沙箱）与
// allow-top-navigation（会把宿主 WebUI 整页导航走）。
// 注意 iframe 的 sandbox 属性只认 HTML 规范里的那几个 token：
// allow-downloads-without-user-activation 只属于 CSP 指令，写在这里浏览器会直接报
// 「is an invalid sandbox flag」。
const pluginSandbox = [
  'allow-scripts', 'allow-forms', 'allow-modals', 'allow-downloads',
  'allow-popups', 'allow-popups-to-escape-sandbox', 'allow-pointer-lock',
  'allow-orientation-lock', 'allow-presentation',
  'allow-top-navigation-by-user-activation', 'allow-storage-access-by-user-activation',
].join(' ');
// 外部页面是独立站点，与宿主本就跨源，可以保留真实源而不削弱隔离。
const externalSandbox = [
  'allow-scripts', 'allow-forms', 'allow-modals', 'allow-downloads',
  'allow-popups', 'allow-popups-to-escape-sandbox', 'allow-same-origin',
  'allow-pointer-lock', 'allow-orientation-lock', 'allow-presentation',
  'allow-top-navigation-by-user-activation',
].join(' ');

function cachedToken(value) {
  try {
    if (value === undefined) return localStorage.getItem(tokenStorageKey) || '';
    if (value) localStorage.setItem(tokenStorageKey, value);
    else localStorage.removeItem(tokenStorageKey);
  } catch {
    // 浏览器禁用本地存储时，仍允许手动登录。
  }
  return '';
}
function storedLogViewMode() {
  try {
    return localStorage.getItem(logViewStorageKey) === 'text' ? 'text' : 'cards';
  } catch {
    return 'cards';
  }
}
function storedTerminalViewMode() {
  try {
    const value = localStorage.getItem(terminalViewStorageKey);
    return ['bubbles', 'cards', 'text'].includes(value) ? value : '';
  } catch {
    return '';
  }
}
function storedNotificationClearTime() {
  try {
    const value = Number(localStorage.getItem(notificationClearStorageKey));
    return Number.isFinite(value) && value > 0 ? value : 0;
  } catch {
    return 0;
  }
}
function storedNotifications() {
  try {
    const clearedAt = storedNotificationClearTime();
    const raw = JSON.parse(localStorage.getItem(notificationStorageKey) || '[]');
    if (!Array.isArray(raw)) return [];
    return raw
      .filter((item) => item && typeof item.message === 'string')
      .map((item, index) => ({
        id: Number(item.id) || index + 1,
        time: Number(item.time) || Date.now(),
        kind: ['info', 'success', 'warning', 'error'].includes(item.kind) ? item.kind : 'info',
        message: String(item.message),
        page: typeof item.page === 'string' ? item.page : '',
        read: Boolean(item.read),
      }))
      .filter((item) => item.time > clearedAt)
      .slice(-notificationLimit);
  } catch {
    return [];
  }
}
function mergeNotifications(...groups) {
  const byId = new Map();
  for (const group of groups) {
    for (const item of group) {
      const existing = byId.get(item.id);
      if (existing) existing.read = existing.read || item.read;
      else byId.set(item.id, { ...item });
    }
  }
  return [...byId.values()]
    .sort((left, right) => left.time - right.time || left.id - right.id)
    .slice(-notificationLimit);
}
function terminalUsesConversation(terminal = state.selected) {
  return terminal?.model === 'virtual_terminal';
}
function terminalViewModeFor(terminal = state.selected) {
  const allowed = terminalUsesConversation(terminal) ? ['bubbles', 'text'] : ['cards', 'text'];
  const stored = storedTerminalViewMode();
  return allowed.includes(stored) ? stored : allowed[0];
}
const state = {
  token: '',
  session: '',
  page: 'dashboard',
  navigationGeneration: 0,
  accounts: [],
  savedAccounts: [],
  accountConnections: {},
  accountNicknames: {},
  accountSearch: '',
  accountCategory: '',
  selectedAccounts: new Set(),
  accountDragging: null,
  pendingAccountsReload: false,
  pendingAccountsRedraw: false,
  accountOperation: false,
  revision: '',
  schema: null,
  plugins: {},
  pluginOrder: [],
  pluginPriority: {},
  priorityRevision: '',
  priorityError: '',
  pluginAccounts: {},
  pluginAccountsList: [],
  pluginAccountsRevision: '',
  pluginAccountsError: '',
  pluginAccountsGeneration: 0,
  pluginAccountsDialog: {
    openGeneration: 0,
    namespace: '',
    initialDisabled: new Set(),
    draftDisabled: new Set(),
    showAll: false,
    search: '',
    saving: false,
    error: '',
    conflict: false,
  },
  accountPluginsDialog: {
    openGeneration: 0,
    selectedHash: '',
    draftByPlugin: new Map(),
    initialByPlugin: new Map(),
    showAll: false,
    search: '',
    saving: false,
    error: '',
    conflict: false,
  },
  pluginTab: 'loaded',
  pluginSearch: '',
  scheduleSettings: null,
  scheduleRequest: 0,
  scheduleSaving: false,
  tkBridgeSettings: null,
  tkBridgeRequest: 0,
  tkBridge: null,
  // 当前菜单弹窗展示的 namespace，用于优先级变更后同步刷新弹窗内容。
  menuNamespace: '',
  menuPriorityDirty: false,
  menuPrioritySaving: false,
  menuPriorityError: '',
  pages: [],
  collapsedPluginGroups: new Set(),
  terminals: [],
  selected: null,
  logs: [],
  logMessageMode: 'op',
  logViewMode: storedLogViewMode(),
  terminalLogs: [],
  terminalViewMode: 'cards',
  notifications: storedNotifications(),
  notificationClearedAt: storedNotificationClearTime(),
  limit: 500,
  dirty: false,
  accountEditGeneration: 0,
  showPath: false,
  editing: null,
  draft: null,
  accountTypeCustom: false,
  streams: new Map(),
  frames: new Map(),
  frameOrder: [],
  frameCacheLimit: 10,
  frame: null,
  frameNamespace: null,
  framePath: null,
  externalPage: null,
  externalFrame: null,
  requests: new Map(),
  seenEvents: new Set(),
  qr: null,
  timer: null,
  uptimeTimer: null,
  uptimeSnapshot: null,
  uptimeClock: null,
  statistics: null,
  statisticsReason: '',
  performanceStatistics: null,
  performanceStatisticsReason: '',
  performanceProcesses: null,
  performanceProcessDetails: {},
  performanceProcessOpen: {},
  performanceProcessDetailGroups: {},
  performanceCategory: 'overview',
  performanceWindow: '1m',
  performanceNavOpen: false,
  dashboardTimer: null,
  authGeneration: 0,
  cachedLogin: false,
  checkingAuth: false,
  sessionRefresh: null,
  sessionCheckedAt: 0,
  sidebarCollapsed: false,
  sidebarOpen: false,
  pluginPagesOpen: false,
  connectionStatus: '',
  actions: { reload: null, update: null, restart: null, exit: null },
  instance: null,
  updateSettings: null,
  updateAvailable: false,
  updateOffer: null,
  updateMessage: null,
  updateSequence: 0,
  pluginReload: null,
  pluginListGeneration: 0,
  pluginPageGeneration: 0,
  pluginEventChain: Promise.resolve(),
  opk: newOpkDraft(),
  market: newMarketState(),
  settings: newSettingsState(),
};
const titles = {
  dashboard: 'dashboard',
  performance: 'performance',
  accounts: 'accounts',
  logs: 'logs',
  terminals: 'terminals',
  plugins: 'plugins',
  notifications: 'notifications',
  themes: 'themes',
  settings: 'settings',
};
function isStatusPage(page) {
  return page === 'dashboard' || page === 'performance';
}
const levels = {
  '-1': 'TRACE',
  0: 'DEBUG',
  1: 'NOTE',
  2: 'INFO',
  3: 'WARN',
  4: 'ERROR',
  5: 'FATAL',
};
const terminalNames = {
  napcat: 'NapCat',
  gocqhttp: 'GoCqhttp',
  walleq: 'WalleQ',
  cwcb: 'ComWeChat',
  opqbot: 'OPQBot',
  virtual_terminal: 'virtual_terminal',
};
const clone = (value) => JSON.parse(JSON.stringify(value));

// 统一走 i18n.js 的 t；语言切换后由 olivos:language-changed 重新渲染动态内容。
const t = (source, params = {}) => (window.OlivOSI18N?.t(source, params) ?? source);
const locale = () => window.OlivOSI18N?.getLocale?.() || 'zh-CN';
const translatedAttributes = new Set(['aria-label', 'title', 'placeholder', 'alt']);

function element(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  if (text !== null && text !== undefined) {
    node.textContent = typeof text === 'string' ? t(text) : text;
  }
  for (const [key, value] of Object.entries(attrs)) {
    node.setAttribute(key, translatedAttributes.has(key) && typeof value === 'string' ? t(value) : value);
  }
  return node;
}
// 用户名、插件名、路径、日志等运行时内容必须原样显示，不能因为恰好命中词典而被翻译。
function rawElement(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  if (text !== null && text !== undefined) node.textContent = text;
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}
function button(text, action, className = '') {
  const node = element('button', text, { type: 'button', class: className });
  node.addEventListener('click', () => Promise.resolve().then(action).catch(notifyError));
  return node;
}
function rawButton(text, action, className = '') {
  const node = rawElement('button', text, { type: 'button', class: className });
  node.addEventListener('click', () => Promise.resolve().then(action).catch(notifyError));
  return node;
}
const notificationKindLabels = {
  info: 'INFO',
  success: 'SUCCESS',
  warning: 'WARN',
  error: 'ERROR',
};
let notificationSequence = 0;

function notificationKindLabel(kind) {
  return notificationKindLabels[kind] || notificationKindLabels.info;
}

function notificationTime(time) {
  const date = new Date(time);
  return Number.isFinite(date.getTime())
    ? date.toLocaleString(locale(), { hour12: false })
    : '';
}

function notificationSourceLabel(page) {
  if (!page) return '';
  return t(Object.hasOwn(titles, page) ? titles[page] : 'plugin_pages');
}

function persistNotifications() {
  try {
    const cutoff = Math.max(state.notificationClearedAt, storedNotificationClearTime());
    state.notificationClearedAt = cutoff;
    state.notifications = mergeNotifications(
      state.notifications.filter((item) => item.time > cutoff),
      storedNotifications().filter((item) => item.time > cutoff),
    );
    localStorage.setItem(notificationStorageKey, JSON.stringify(state.notifications));
    if (state.notificationClearedAt) {
      localStorage.setItem(notificationClearStorageKey, String(state.notificationClearedAt));
    }
  } catch {
    // 存储不可用时仅保留当前页面内记录。
  }
}

function syncNotificationsFromStorage() {
  const cutoff = Math.max(state.notificationClearedAt, storedNotificationClearTime());
  state.notificationClearedAt = cutoff;
  const merged = mergeNotifications(
    state.notifications.filter((item) => item.time > cutoff),
    storedNotifications().filter((item) => item.time > cutoff),
  );
  if (state.page === 'notifications') {
    for (const item of merged) item.read = true;
  }
  const changed = JSON.stringify(merged) !== JSON.stringify(state.notifications);
  state.notifications = merged;
  updateNotificationBadge();
  if (state.page === 'notifications') renderNotifications();
  if (!changed) return;
  try {
    // 把合并结果写回共享存储，让其他标签页收敛；内容相同时不再写回，避免循环。
    localStorage.setItem(notificationStorageKey, JSON.stringify(merged));
  } catch {
    // 存储不可用时只保留本标签页结果。
  }
}

function updateNotificationBadge({ immediate = false } = {}) {
  const badge = $('notification-badge');
  if (!badge) return;
  const unread = state.notifications.filter((item) => !item.read).length;
  updateAnimatedBadge(badge, unread > 99 ? '99+' : String(unread), unread > 0, { immediate });
}

function recordNotification(message, kind = 'info', page = state.page) {
  const text = typeof message === 'string' ? t(message) : String(message);
  const item = {
    id: Date.now() * 1000 + notificationSequence++,
    time: Date.now(),
    kind,
    message: text,
    page,
    read: state.page === 'notifications',
  };
  state.notifications.push(item);
  if (state.notifications.length > notificationLimit) {
    state.notifications.splice(0, state.notifications.length - notificationLimit);
  }
  persistNotifications();
  updateNotificationBadge();
  if (state.page === 'notifications') renderNotifications({ highlightNewest: true });
  return item;
}

function showToast(item, { reveal = false } = {}) {
  const stack = $('toast-stack');
  if (!stack) return;
  while (stack.children.length >= 4) stack.firstElementChild.remove();
  const toast = rawElement('div', null, {
    class: 'toast',
    'data-kind': item.kind,
    role: item.kind === 'error' ? 'alert' : 'status',
  });
  toast.append(rawElement('span', notificationKindLabel(item.kind), { class: 'toast-kind' }));
  toast.append(rawElement('span', item.message, { class: 'toast-message' }));
  const close = rawElement('button', '×', {
    type: 'button',
    class: 'toast-close',
    'aria-label': t('close_notification'),
  });
  toast.append(close);
  stack.append(toast);
  const duration = state.toastDurations?.[reveal ? 'reveal' : item.kind] ??
    (reveal ? 10000 : item.kind === 'error' ? 8000 : 5000);
  let timer = 0;
  let hovered = false;
  let focused = false;
  const schedule = () => {
    window.clearTimeout(timer);
    if (hovered || focused) return;
    timer = window.setTimeout(() => dismissToast(toast), duration);
  };
  const pause = () => window.clearTimeout(timer);
  toast.addEventListener('mouseenter', () => {
    hovered = true;
    pause();
  });
  toast.addEventListener('mouseleave', () => {
    hovered = false;
    schedule();
  });
  toast.addEventListener('focusin', () => {
    focused = true;
    pause();
  });
  toast.addEventListener('focusout', (event) => {
    if (toast.contains(event.relatedTarget)) return;
    focused = false;
    schedule();
  });
  close.addEventListener('click', () => {
    window.clearTimeout(timer);
    dismissToast(toast);
  });
  schedule();
}

function renderNotifications({ highlightNewest = false, animateEmpty = false } = {}) {
  const list = $('notification-list');
  if (!list || clearingNotifications) return;
  list.classList.remove('is-clearing');
  list.replaceChildren();
  const items = [...state.notifications].reverse();
  items.forEach((item, index) => {
    const row = rawElement('article', null, {
      class: highlightNewest && index === 0 ? 'notification-item is-new' : 'notification-item',
      'data-kind': item.kind,
      role: 'listitem',
    });
    const head = element('div', null, { class: 'notification-head' });
    head.append(rawElement('span', notificationKindLabel(item.kind), { class: 'notification-kind' }));
    const time = notificationTime(item.time);
    if (time) head.append(rawElement('time', time, { class: 'notification-time' }));
    row.append(head);
    row.append(rawElement('p', item.message, { class: 'notification-message' }));
    const source = notificationSourceLabel(item.page);
    if (source) row.append(rawElement('span', source, { class: 'notification-source' }));
    list.append(row);
  });
  const empty = $('notification-empty');
  const shouldShowEmpty = items.length === 0;
  empty.hidden = !shouldShowEmpty;
  if (animateEmpty && shouldShowEmpty) restartMotionClass(empty, 'is-entering', 200);
  $('notification-clear').disabled = items.length === 0 || clearingNotifications;
  $('notification-count').textContent = t('notifications_2', {
    0: items.length,
    1: notificationLimit,
  });
}

function markNotificationsRead() {
  let changed = false;
  for (const item of state.notifications) {
    if (!item.read) {
      item.read = true;
      changed = true;
    }
  }
  if (changed) {
    persistNotifications();
    updateNotificationBadge();
  }
}

function clearNotifications() {
  if (!state.notifications.length || clearingNotifications) return;
  if (!window.confirm(t('clear_all_notifications'))) return;
  const maxId = state.notifications.reduce((max, item) => Math.max(max, item.id || 0), 0);
  const clearedAt = Math.max(state.notificationClearedAt, Date.now());
  const clearBtn = $('notification-clear');
  const list = $('notification-list');
  const ms = document.hidden ? 0 : motionMs(230);
  const commit = () => {
    clearingNotifications = false;
    state.notifications = state.notifications.filter((item) => (item.id || 0) > maxId);
    state.notificationClearedAt = Math.max(state.notificationClearedAt, clearedAt);
    persistNotifications();
    updateNotificationBadge();
    renderNotifications({ animateEmpty: true });
  };
  if (ms === 0 || !list) {
    commit();
    return;
  }
  clearingNotifications = true;
  if (clearBtn) clearBtn.disabled = true;
  cancelMotion(list);
  list.classList.add('is-clearing');
  const timer = window.setTimeout(() => {
    if (motionTimers.get(list) === timer) motionTimers.delete(list);
    commit();
  }, ms);
  motionTimers.set(list, timer);
}

function notify(message, { reveal = false, kind = 'info', page = state.page } = {}) {
  const item = recordNotification(message, kind, page);
  showToast(item, { reveal });
}

function localizeNetworkError(error) {
  if (!error) return error;
  const message = String(error.message || '').trim();
  if (error.name === 'TypeError' && /^(failed to fetch|networkerror|load failed|network request failed)$/i.test(message)) {
    const localized = new Error(t('network_request_failed_check_network_or_service_and_retry'));
    localized.name = 'NetworkError';
    localized.cause = error;
    localized.status = error.status;
    localized.authHandled = error.authHandled;
    localized.authObsolete = error.authObsolete;
    return localized;
  }
  return error;
}
function notifyError(error) {
  if (error.authHandled || error.authObsolete) return;
  const normalized = localizeNetworkError(error);
  notify(normalized.message || String(normalized), { kind: 'error' });
}

function themeOrigin(theme) {
  if (theme.origin === 'plugin' || theme.origin === 'user') return theme.origin;
  return theme.builtin === false ? 'plugin' : 'builtin';
}
function themeSourceLabel(theme) {
  const origin = themeOrigin(theme);
  if (origin === 'plugin') {
    const name = theme.source?.name || theme.source?.namespace || '?';
    return t('theme_from_plugin', { 0: name });
  }
  if (origin === 'user') return t('theme_origin_user');
  return '';
}
async function deleteTheme(theme) {
  if (!window.confirm(t('theme_delete_confirm', { 0: theme.name }))) return;
  await api(`/api/themes/${encodeURIComponent(theme.id)}`, { method: 'DELETE' });
  notify(t('theme_deleted', { 0: theme.name }), { kind: 'success' });
  window.location.reload();
}
function showThemesReloadNotice() {
  const banner = $('themes-reload-banner');
  if (banner) banner.hidden = false;
}
function renderThemes({ measure = true } = {}) {
  const list = $('theme-list');
  const modeHost = $('theme-mode-switch');
  if (!list || !modeHost || !window.OlivOSThemes) return;
  const current = window.OlivOSThemes.current();
  const title = t('current_theme', { 0: current.name });
  if ($('theme-current').textContent !== title) $('theme-current').textContent = title;

  const forcedScheme = Boolean(current.darkOnly || current.lightOnly);
  modeHost.setAttribute('aria-disabled', String(forcedScheme));
  const displayMode = current.darkOnly ? 'dark' : current.lightOnly ? 'light' : current.mode;
  const modes = [
    ['system', 'follow_system'],
    ['light', 'light'],
    ['dark', 'dark'],
  ];
  // 复用既有三个按钮节点以保留分段滑块过渡，不改变 button:nth-child(n) 顺序。
  const canReuse = modeHost.children.length === modes.length &&
    modes.every(([value], index) => modeHost.children[index].dataset.themeMode === value);
  if (!canReuse) modeHost.replaceChildren();
  modes.forEach(([value, label], index) => {
    let btn;
    if (canReuse) {
      btn = modeHost.children[index];
      const text = t(label);
      if (btn.textContent !== text) btn.textContent = text;
      btn.classList.toggle('active', displayMode === value);
      btn.setAttribute('aria-pressed', String(displayMode === value));
    } else {
      btn = element('button', label, {
        type: 'button',
        'data-theme-mode': value,
        class: displayMode === value ? 'active' : '',
        'aria-pressed': String(displayMode === value),
      });
      btn.addEventListener('click', () => window.OlivOSThemes.setMode(value));
      modeHost.append(btn);
    }
    btn.disabled = forcedScheme;
    if (forcedScheme) {
      btn.setAttribute('aria-disabled', 'true');
      btn.title = t(current.darkOnly ? 'this_theme_only_provides_a_dark_appearance' : 'this_theme_only_provides_a_light_appearance');
    } else {
      btn.removeAttribute('aria-disabled');
      btn.removeAttribute('title');
    }
  });

  const themes = window.OlivOSThemes.list();
  const reuseCards = list.children.length === themes.length &&
    themes.every((theme, index) => {
      const card = list.children[index];
      return card.dataset.themeId === theme.id &&
        card.dataset.themeOrigin === themeOrigin(theme) &&
        card.dataset.themeSource === (theme.source?.namespace || '');
    });
  if (!reuseCards) list.replaceChildren();
  for (const [index, theme] of themes.entries()) {
    const scheme = theme.darkOnly ? 'dark' : theme.lightOnly ? 'light' : current.scheme;
    const checked = theme.id === current.id;
    const origin = themeOrigin(theme);
    if (reuseCards) {
      // 保留预览、键盘焦点和滚动位置。主题注册表变化时才重建卡片。
      const card = list.children[index];
      const preview = card.querySelector('.theme-preview');
      if (preview.dataset.previewScheme !== scheme) preview.dataset.previewScheme = scheme;
      const name = card.querySelector('.theme-card-name');
      const description = card.querySelector('.theme-card-desc');
      if (name.textContent !== theme.name) name.textContent = theme.name;
      if (description.textContent !== theme.description) description.textContent = theme.description;
      const originNode = card.querySelector('.theme-card-origin');
      if (originNode) originNode.textContent = themeSourceLabel(theme);
      const remove = card.querySelector('.theme-card-delete');
      if (remove) {
        remove.textContent = t('theme_delete');
        remove.setAttribute('aria-label', t('theme_delete_named', { 0: theme.name }));
      }
      if (card.getAttribute('aria-checked') !== String(checked)) {
        card.setAttribute('aria-checked', String(checked));
        if (checked) card.querySelector('.theme-card-head').append(rawElement('span', '✓', { class: 'theme-card-check' }));
        else card.querySelector('.theme-card-check')?.remove();
      }
      continue;
    }
    const card = element('div', null, {
      class: 'theme-card',
      role: 'radio',
      tabindex: '0',
      'aria-checked': String(checked),
      'data-theme-id': theme.id,
      'data-dark-only': String(Boolean(theme.darkOnly)),
      'data-light-only': String(Boolean(theme.lightOnly)),
      'data-theme-origin': origin,
      'data-theme-source': theme.source?.namespace || '',
    });
    const preview = element('span', null, {
      class: 'theme-preview',
      'data-theme-preview': theme.id,
      'data-preview-scheme': scheme,
      'aria-hidden': 'true',
    });
    const previewSidebar = element('span', null, { class: 'theme-preview-sidebar' });
    for (let index = 0; index < 3; index += 1) {
      const nav = element('span', null, {
        class: `theme-preview-nav${index === 0 ? ' is-active' : ''}`,
      });
      nav.append(element('span', null, { class: 'theme-preview-nav-dot' }));
      nav.append(element('span', null, { class: 'theme-preview-nav-label' }));
      previewSidebar.append(nav);
    }
    const previewMain = element('span', null, { class: 'theme-preview-main' });
    const previewHead = element('span', null, { class: 'theme-preview-head' });
    previewHead.append(rawElement('span', 'Aa', { class: 'theme-preview-title' }));
    previewHead.append(rawElement('span', 'INFO', { class: 'theme-preview-badge' }));
    previewMain.append(previewHead);
    const previewCard = element('span', null, { class: 'theme-preview-card' });
    previewCard.append(element('span', null, { class: 'theme-preview-line' }));
    previewCard.append(element('span', null, { class: 'theme-preview-line short' }));
    const previewControls = element('span', null, { class: 'theme-preview-controls' });
    previewControls.append(element('span', null, { class: 'theme-preview-input' }));
    previewControls.append(element('span', null, { class: 'theme-preview-button' }));
    previewCard.append(previewControls);
    previewMain.append(previewCard);
    const previewLog = element('span', null, { class: 'theme-preview-log' });
    previewLog.append(element('span', null, { class: 'theme-preview-log-level' }));
    previewLog.append(element('span', null, { class: 'theme-preview-log-line' }));
    previewLog.append(element('span', null, { class: 'theme-preview-log-line short' }));
    previewMain.append(previewLog);
    preview.append(previewSidebar, previewMain);
    card.append(preview);
    const head = element('span', null, { class: 'theme-card-head' });
    head.append(rawElement('span', theme.name, { class: 'theme-card-name' }));
    const sourceLabel = themeSourceLabel(theme);
    if (sourceLabel) {
      head.append(rawElement('span', sourceLabel, { class: 'theme-card-origin' }));
    }
    if (checked) {
      head.append(rawElement('span', '✓', { class: 'theme-card-check' }));
    }
    card.append(head);
    card.append(rawElement('span', theme.description, { class: 'theme-card-desc' }));
    if (origin !== 'builtin') {
      const remove = rawElement('button', t('theme_delete'), {
        type: 'button',
        class: 'theme-card-delete',
        'aria-label': t('theme_delete_named', { 0: theme.name }),
      });
      remove.addEventListener('click', (event) => {
        event.stopPropagation();
        deleteTheme(theme).catch(notifyError);
      });
      card.append(remove);
    }
    card.addEventListener('click', () => window.OlivOSThemes.apply(theme.id));
    card.addEventListener('keydown', (event) => {
      if (event.target !== card) return;
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        window.OlivOSThemes.apply(theme.id);
      }
    });
    list.append(card);
  }
  if (measure) syncSegmentedIndicator(modeHost, { immediate: !canReuse });
}

async function api(path, options = {}, discardObsolete = null) {
  const generation = state.authGeneration;
  const { authMessage, jsonText, ...requestOptions } = options;
  const headers = {
    'X-Auth-Token': state.token,
    'Accept-Language': locale(),
    'X-OlivOS-Language': locale(),
    ...requestOptions.headers,
  };
  if (jsonText !== undefined || (requestOptions.body !== undefined && !(requestOptions.body instanceof FormData))) {
    headers['Content-Type'] = 'application/json';
    requestOptions.body = jsonText ?? JSON.stringify(requestOptions.body);
  }
  let response;
  try {
    response = await fetch(path, { ...requestOptions, headers });
  } catch (rawError) {
    let error = localizeNetworkError(rawError);
    if (generation !== state.authGeneration) error.authObsolete = true;
    else if (error?.name !== 'AbortError' && path !== '/api/login' && path !== '/api/restart' &&
        waitForRestartOnUnavailable(generation)) {
      error.authHandled = true;
    }
    throw error;
  }
  const data = await response.json().catch(() => ({ error: t('request_failed', { 0: response.status }) }));
  // 旧登录状态的响应不再改变当前页面，避免覆盖失效提示或打断重新登录。
  if (generation !== state.authGeneration) {
    if (response.ok && discardObsolete) discardObsolete(data);
    throw Object.assign(new Error(t('sign_in_state_changed')), { authObsolete: true });
  }
  if (!response.ok) {
    // 重启停机期间反代可能先于 health 轮询返回 502/503/504/52x，立即退回登录页并静音本次错误。
    if ((response.status === 502 || response.status === 503 || response.status === 504 || response.status >= 520) &&
        path !== '/api/login' && path !== '/api/restart' && waitForRestartOnUnavailable(generation)) {
      const error = new Error();
      error.status = response.status;
      error.code = data.code;
      error.data = data;
      error.authHandled = true;
      throw error;
    }
    const authHandled = response.status === 401 || response.status === 403;
    let message = data.error || t('request_failed', { 0: response.status });
    if (authHandled) {
      if (path !== '/api/login' && path !== '/api/update/install' && waitForUpdateAfterLogout()) {
        throw Object.assign(new Error(), { authHandled: true });
      }
      // 登录请求展示具体原因；其他请求认证失效时静默退回登录页。
      if (path !== '/api/login') {
        message = '';
      }
      if (authMessage !== undefined && authMessage !== null) {
        message = authMessage;
      }
      let recovered = false;
      const restart = state.actions.restart;
      if (path !== '/api/login' && restart?.instanceId && restart.authGeneration === generation) {
        try {
          const health = await readInstanceHealth();
          const replaced = state.actions.restart === restart && !restart.cancelled &&
            !!health?.instance_id && health.instance_id !== restart.instanceId;
          if (replaced && health.ready === false && restart.startedAt != null) {
            if (generation !== state.authGeneration) {
              throw Object.assign(new Error(t('sign_in_state_changed')), { authObsolete: true });
            }
            waitForRestartAfterLogout(restart);
            throw Object.assign(new Error(), { authHandled: true });
          }
          recovered = replaced && health.ready !== false;
        } catch (error) {
          if (error?.authHandled || error?.authObsolete) throw error;
          // 断网或同一实例认证失效仍按普通登录错误处理。
        }
        if (generation !== state.authGeneration) {
          throw Object.assign(new Error(t('sign_in_state_changed')), { authObsolete: true });
        }
      }
      resetLogin(recovered ? t('olivos_is_back_online_sign_in_again') : message, recovered ? 'success' : 'error');
    }
    const error = new Error(message);
    error.status = response.status;
    error.code = data.code;
    error.data = data;
    error.authHandled = authHandled;
    throw error;
  }
  return data;
}
async function readInstanceHealth() {
  const response = await fetch('/api/health', { cache: 'no-store', signal: AbortSignal.timeout(3000) });
  return response.ok ? response.json() : null;
}
function renderVersionNumber(node, data) {
  if (data.current_tag && Number.isInteger(data.svn)) {
    // 窄屏允许在 SVN 前换行，版本标签本身不包含括号。
    node.replaceChildren(data.current_tag, document.createElement('wbr'), `(${data.svn})`);
  } else {
    node.textContent = data.version || '';
  }
}
// 版本信息在登录前也需要可见；health 是唯一无需认证的 API。
async function loadPublicVersion() {
  const version = $('login-version');
  if (!version) return;
  try {
    const response = await fetch('/api/health', { headers: { Accept: 'application/json' } });
    if (!response.ok) return;
    const data = await response.json();
    const label = version.querySelector('[data-version-number]');
    renderVersionNumber(label, data);
    const number = label.textContent;
    const slogan = typeof data.version_slogan === 'string' ? data.version_slogan.trim() : '';
    if (!number) return;
    const sloganElement = version.querySelector('[data-version-slogan]');
    const separator = version.querySelector('[data-version-separator]');
    sloganElement.textContent = slogan;
    sloganElement.hidden = !slogan;
    separator.hidden = !slogan;
    version.title = slogan ? number + ' · ' + slogan : number;
    version.hidden = false;
  } catch {
    // 版本信息只用于展示，接口不可用时保持隐藏，不影响登录。
  }
}
function bind(id, action, event = 'click') {
  $(id).addEventListener(event, async (ev) => {
    try {
      await action(ev);
    } catch (error) {
      notifyError(error);
    }
  });
}
let sidebarReturnFocus = null;
let sidebarSwipe = null;
let suppressSidebarSwipeClick = false;
let suppressSidebarSwipeClickTimer = null;
const sidebarSwipeOpenDistance = 44;
const sidebarSwipeCloseDistance = 36;

function clearSuppressSidebarSwipeClick() {
  suppressSidebarSwipeClick = false;
  if (suppressSidebarSwipeClickTimer !== null) {
    clearTimeout(suppressSidebarSwipeClickTimer);
    suppressSidebarSwipeClickTimer = null;
  }
}

function armSuppressSidebarSwipeClick() {
  suppressSidebarSwipeClick = true;
  if (suppressSidebarSwipeClickTimer !== null) {
    clearTimeout(suppressSidebarSwipeClickTimer);
  }
  suppressSidebarSwipeClickTimer = setTimeout(() => {
    suppressSidebarSwipeClick = false;
    suppressSidebarSwipeClickTimer = null;
  }, 450);
}

const sidebarSwipeControls =
  'input:not([type="checkbox"]):not([type="radio"]), textarea, select, [contenteditable], ' +
  'iframe, canvas, [role="slider"], .account-drag-handle:not(:disabled), .select-menu';
const sidebarSwipeCloseControls =
  'button, a[href], input, select, textarea, label, summary, iframe, canvas, ' +
  '[contenteditable], [draggable="true"], [tabindex]:not([tabindex="-1"]), ' +
  '[role="button"], [role="link"], [role="slider"], [role="tab"], [role="option"], .select-menu';

function clearSidebarSwipe() {
  if (sidebarSwipe && sidebarSwipe.progress !== null) {
    document.removeEventListener('touchmove', preventSidebarSwipeScroll);
    $('shell').classList.remove('sidebar-swiping');
    $('sidebar').style.removeProperty('transform');
    $('sidebar-backdrop').style.removeProperty('opacity');
    sidebarSwipe.frame?.style.removeProperty('opacity');
  }
  sidebarSwipe = null;
}

function startSidebarSwipe(event) {
  clearSuppressSidebarSwipeClick();
  if (event.pointerType !== 'touch') return;
  clearSidebarSwipe();
  if (!event.isPrimary) return;
  const shell = $('shell');
  if (!sidebarIsMobile() || shell.hidden || state.accountDragging || state.performanceNavOpen ||
      document.querySelector('dialog[open]') || selectMenuState.select || activeSplitMenu ||
      !$('plugin-options-popover').hidden || !$('terminal-drawer').hidden ||
      window.visualViewport?.scale > 1.02 || window.getSelection()?.isCollapsed === false) return;
  const target = event.target;
  const open = state.sidebarOpen;
  if (!(target instanceof Element)) return;
  if (open) {
    if (!target.closest('#sidebar, #sidebar-backdrop')) return;
    const control = target.closest(sidebarSwipeCloseControls);
    if (control && !control.matches(
      '#navigation button, #plugin-navigation-toggle, .plugin-group-toggle, .plugin-link-entry, .plugin-link-external',
    )) return;
  } else {
    if (!target.closest('#shell > main') || (state.page === 'plugin-page' &&
        !target.closest('#shell > main > header'))) return;
    if (target.closest(sidebarSwipeControls)) return;
  }
  // 打开时给浏览器原生边缘手势留出空间；已打开的抽屉可以就近收起。
  if (!open && (event.clientX < 16 || event.clientX > document.documentElement.clientWidth - 16)) return;
  for (let node = target; node && node !== shell; node = node.parentElement) {
    if (node.scrollWidth <= node.clientWidth + 1 || !/^(auto|scroll)$/.test(getComputedStyle(node).overflowX)) continue;
    if (node.scrollLeft > 1) return;
  }
  sidebarSwipe = {
    id: event.pointerId, x: event.clientX, y: event.clientY, open,
    backdropTap: open && Boolean(target.closest('#sidebar-backdrop')), width: 0,
    time: event.timeStamp, lastTime: event.timeStamp, distance: 0, peak: 0, forward: false, progress: null,
  };
}

function sidebarSwipeHasDirection(distance, dy) {
  return distance >= 8 && distance >= dy * 1.15;
}

function moveSidebarSwipe(event) {
  const swipe = sidebarSwipe;
  if (swipe?.id !== event.pointerId) return;
  const dx = event.clientX - swipe.x;
  const distance = (swipe.open ? -1 : 1) * dx;
  const shell = $('shell');
  if (swipe.progress === null) {
    const dy = Math.abs(event.clientY - swipe.y);
    if ((dy >= 10 && dy > Math.abs(dx) * 1.2) || distance <= -10) {
      clearSidebarSwipe();
      return;
    }
    // 斜着起手时先等方向变清楚，不因第一帧恰好对角就放弃整个手势。
    if (!sidebarSwipeHasDirection(distance, dy)) return;
    const rect = $('sidebar').getBoundingClientRect();
    swipe.width = rect.width;
    swipe.start = Math.max(0, Math.min(rect.width, rect.right));
    swipe.frame = $('sidebar-frame');
    try {
      shell.setPointerCapture(event.pointerId);
    } catch {
      // 合成触控可能没有可捕获的指针，仍用 document 级监听处理手势。
    }
    armSuppressSidebarSwipeClick();
    hideSidebarScrollbar();
    shell.classList.add('sidebar-swiping');
    document.addEventListener('touchmove', preventSidebarSwipeScroll, { passive: false });
  }
  if (distance !== swipe.distance) {
    swipe.forward = distance > swipe.distance;
    swipe.distance = distance;
    swipe.lastTime = event.timeStamp;
    swipe.peak = Math.max(swipe.peak, distance);
  }
  // 装帧与遮罩反向渐变，不在主内容树上逐帧更新继承属性。
  const visible = Math.max(0, Math.min(swipe.width, swipe.start + dx));
  swipe.progress = visible / swipe.width;
  if (swipe.frame) swipe.frame.style.opacity = String(1 - swipe.progress);
  $('sidebar').style.transform = `translate3d(${visible - swipe.width}px, 0, 0)`;
  $('sidebar-backdrop').style.opacity = String(swipe.progress);
}

function preventSidebarSwipeScroll(event) {
  // 横向拖动锁定后仅阻断单指触摸滚动，避免合成器残留惯性吞掉下一次轻点的 click，同时保留双指缩放。
  if (sidebarSwipe && sidebarSwipe.progress !== null && event.touches.length === 1 && event.cancelable) {
    event.preventDefault();
  }
}

function endSidebarSwipe(event) {
  const swipe = sidebarSwipe;
  if (swipe?.id !== event.pointerId) return;
  if (swipe.progress === null) {
    const isBackdropTap =
      swipe.backdropTap &&
      Math.hypot(event.clientX - swipe.x, event.clientY - swipe.y) < 10 &&
      event.target instanceof Element &&
      Boolean(event.target.closest('#sidebar-backdrop'));
    clearSidebarSwipe();
    if (isBackdropTap) {
      armSuppressSidebarSwipeClick();
      setSidebarOpen(false);
    }
    return;
  }
  const distance = (swipe.open ? -1 : 1) * (event.clientX - swipe.x);
  const threshold = swipe.open ? Math.min(sidebarSwipeCloseDistance, Math.max(16, swipe.x * 0.55)) :
    sidebarSwipeOpenDistance;
  // 快甩可以更短，但停顿、回拖或可辨认的反向收尾不触发助推。
  const flick = distance >= 22 && swipe.forward && distance >= swipe.peak - 4 &&
    event.timeStamp - swipe.lastTime <= 80 && distance >= (event.timeStamp - swipe.time) * 0.45;
  armSuppressSidebarSwipeClick();
  setSidebarOpen(distance >= threshold || flick ? !swipe.open : swipe.open);
}

function sidebarIsMobile() {
  return mobileSidebarQuery.matches;
}
function sidebarScrollTarget() {
  return document.querySelector('#sidebar .sidebar-scroll');
}
function hideSidebarScrollbar() {
  overlayScrollbarAPI?.hide(sidebarScrollTarget());
}
function refreshSidebarScrollbar() {
  overlayScrollbarAPI?.refresh(sidebarScrollTarget());
}
function performanceNavIsMobile() {
  return performanceNavMobileQuery.matches;
}
function toggleSidebar() {
  if (sidebarIsMobile()) setSidebarOpen(!state.sidebarOpen);
  else setSidebarCollapsed(!state.sidebarCollapsed);
}
function updateSidebarToggle() {
  const sidebar = $('sidebar');
  const mobile = sidebarIsMobile();
  const expanded = mobile ? state.sidebarOpen : !state.sidebarCollapsed;
  const label = t(mobile
    ? state.sidebarOpen ? 'close_sidebar' : 'open_sidebar'
    : state.sidebarCollapsed ? 'expand_sidebar' : 'collapse_sidebar');
  document.querySelectorAll('[data-sidebar-toggle]').forEach((toggle) => {
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.setAttribute('aria-label', label);
    toggle.title = label;
  });
  if (mobile) sidebar.setAttribute('aria-hidden', String(!state.sidebarOpen));
  else sidebar.removeAttribute('aria-hidden');
}
function positionPluginPagesFlyout() {
  const rail = $('plugin-pages-rail');
  const navigation = $('plugin-navigation');
  if (!rail || !navigation) return;
  const rect = rail.getBoundingClientRect();
  const top = Math.min(Math.max(8, rect.top), Math.max(8, window.innerHeight - 240));
  navigation.style.setProperty('--plugin-pages-top', `${top}px`);
}

function setPluginPagesOpen(open, { restoreFocus = true } = {}) {
  open = Boolean(open && state.sidebarCollapsed && !sidebarIsMobile());
  const rail = $('plugin-pages-rail');
  if (open && (!rail || rail.hidden)) open = false;
  if (state.pluginPagesOpen === open) {
    rail?.setAttribute('aria-expanded', String(open));
    return;
  }
  state.pluginPagesOpen = open;
  $('shell').dataset.pluginPagesOpen = String(open);
  rail?.setAttribute('aria-expanded', String(open));
  if (open) {
    // 收起插件页导航的偏好不能阻止窄栏浮层；打开入口时临时展开。
    $('plugin-links').hidden = false;
    $('plugin-navigation-toggle').setAttribute('aria-expanded', 'true');
    positionPluginPagesFlyout();
    requestAnimationFrame(() => {
      $('plugin-links').querySelector('.plugin-link-entry')?.focus({ preventScroll: true });
    });
  } else if (restoreFocus) {
    rail?.focus({ preventScroll: true });
  }
}

let sidebarMotion = null;
function stopSidebarMotion() {
  if (!sidebarMotion) return;
  sidebarMotion.rail.cancel();
  sidebarMotion.content.cancel();
  sidebarMotion = null;
}

function setSidebarCollapsed(collapsed, persist = true) {
  if (!collapsed) setPluginPagesOpen(false, { restoreFocus: false });
  if (collapsed) hideSidebarScrollbar();
  const shell = $('shell');
  const rail = $('sidebar');
  const duration = collapsed !== state.sidebarCollapsed && !shell.hidden && !sidebarIsMobile() && rail.animate
    ? motionMs(180) : 0;
  // 反向点击从当前可见宽度接续，不跳回上次过渡的终点。
  const from = duration ? rail.getBoundingClientRect().width : 0;
  if (collapsed !== state.sidebarCollapsed) stopSidebarMotion();
  state.sidebarCollapsed = collapsed;
  shell.dataset.sidebarCollapsed = String(collapsed);
  if (duration && from) {
    const main = shell.querySelector('main');
    const to = rail.offsetWidth;
    const width = main.offsetWidth;
    if (width && from !== to) {
      // 主区域只排版最终宽度一次，过渡时右边缘不动，避免每帧重排长列表、图表和 iframe。
      const timing = { duration, easing: 'ease' };
      const motion = {
        rail: rail.animate([{ width: `${from}px` }, { width: `${to}px` }], timing),
        content: main.animate([
          { transform: `scaleX(${(width + to - from) / width})` }, { transform: 'none' },
        ], timing),
      };
      sidebarMotion = motion;
      motion.rail.onfinish = () => {
        if (sidebarMotion !== motion) return;
        sidebarMotion = null;
        if (!collapsed) refreshSidebarScrollbar();
      };
    }
  }
  if (!collapsed && !sidebarMotion) requestAnimationFrame(refreshSidebarScrollbar);
  if (persist) {
    try {
      localStorage.setItem(sidebarStorageKey, String(collapsed));
    } catch {
      // 禁用存储时只在当前页面保留折叠状态。
    }
  }
  updateSidebarToggle();
}
function setSidebarOpen(open, { restoreFocus = true } = {}) {
  clearSidebarSwipe();
  open = sidebarIsMobile() && open;
  if (!open) closeSelectMenu();
  if (state.sidebarOpen === open) {
    if (!open) hideSidebarScrollbar();
    updateSidebarToggle();
    return;
  }
  if (open) {
    if (state.performanceNavOpen) setPerformanceNavOpen(false, { restoreFocus: false });
    sidebarReturnFocus = document.activeElement;
  } else {
    hideSidebarScrollbar();
  }
  state.sidebarOpen = open;
  $('shell').dataset.sidebarOpen = String(open);
  document.body.classList.toggle('sidebar-open', open);
  updateSidebarToggle();
  if (open) {
    requestAnimationFrame(refreshSidebarScrollbar);
    $('sidebar-close').focus({ preventScroll: true });
  } else if (restoreFocus) {
    const previous = sidebarReturnFocus;
    (previous?.isConnected && previous !== document.body ? previous : $('sidebar-toggle'))
      .focus({ preventScroll: true });
  }
  if (!open) sidebarReturnFocus = null;
}
function syncSidebarMode() {
  stopSidebarMotion();
  clearSidebarSwipe();
  if (!sidebarIsMobile()) setSidebarOpen(false, { restoreFocus: false });
  else setPluginPagesOpen(false, { restoreFocus: false });
  updateSidebarToggle();
}
function syncPerformanceNavMode() {
  if (!performanceNavIsMobile()) {
    setPerformanceNavOpen(false, { restoreFocus: false });
  }
}
function initializeSidebar() {
  document.addEventListener('pointerdown', startSidebarSwipe, { passive: true });
  document.addEventListener('pointermove', moveSidebarSwipe, { passive: true });
  document.addEventListener('pointerup', endSidebarSwipe, { passive: true });
  document.addEventListener('pointercancel', (event) => {
    if (sidebarSwipe?.id === event.pointerId) clearSidebarSwipe();
  }, { passive: true });
  document.addEventListener('keydown', clearSuppressSidebarSwipeClick, true);
  document.addEventListener('click', (event) => {
    // 有的移动浏览器仍把触屏合成成鼠标 click，不能只匹配 pointerId；
    // 复选框/开关在 label 转发或触控合成时也可能携带 detail === 0，统一依赖 pointerdown/keydown 清除。
    if (!suppressSidebarSwipeClick || !event.isTrusted) return;
    clearSuppressSidebarSwipeClick();
    event.preventDefault();
    event.stopImmediatePropagation();
  }, true);
  window.addEventListener('resize', clearSidebarSwipe);
  window.addEventListener('resize', stopSidebarMotion);
  reducedMotionQuery.addEventListener?.('change', stopSidebarMotion);
  if (!CSS.supports('touch-action', 'pan-right pan-y pinch-zoom')) {
    // Safari 不支持方向限制。只取消容器左端已符合侧栏手势的右滑，保留原生滚动。
    $('shell').addEventListener('touchmove', (event) => {
      const swipe = sidebarSwipe;
      if (!swipe || swipe.open || event.touches.length !== 1 || !event.cancelable) return;
      const touch = event.touches[0];
      const dy = Math.abs(touch.clientY - swipe.y);
      if (swipe.progress !== null || sidebarSwipeHasDirection(touch.clientX - swipe.x, dy)) {
        event.preventDefault();
      }
    }, { passive: false });
  }
  let collapsed = false;
  try {
    collapsed = localStorage.getItem(sidebarStorageKey) === 'true';
  } catch {
    // 禁用存储时保持默认展开。
  }
  setSidebarCollapsed(collapsed, false);
  setSidebarOpen(false, { restoreFocus: false });
  if (mobileSidebarQuery.addEventListener) {
    mobileSidebarQuery.addEventListener('change', syncSidebarMode);
  } else {
    mobileSidebarQuery.addListener(syncSidebarMode);
  }
  if (performanceNavMobileQuery.addEventListener) {
    performanceNavMobileQuery.addEventListener('change', syncPerformanceNavMode);
  } else {
    performanceNavMobileQuery.addListener(syncPerformanceNavMode);
  }
}
let performanceNavReturnFocus = null;
function setPerformanceNavOpen(open, { restoreFocus = true } = {}) {
  open = performanceNavIsMobile() && open;
  const toggle = $('performance-nav-toggle');
  if (state.performanceNavOpen === open) {
    if (toggle) toggle.setAttribute('aria-expanded', String(open));
    return;
  }
  if (open) {
    if (state.sidebarOpen) setSidebarOpen(false, { restoreFocus: false });
    performanceNavReturnFocus = document.activeElement;
  }
  state.performanceNavOpen = open;
  document.body.classList.toggle('performance-nav-open', open);
  if (toggle) toggle.setAttribute('aria-expanded', String(open));
  const drawer = $('performance-nav-drawer');
  if (drawer) {
    if (open) {
      drawer.setAttribute('role', 'dialog');
      drawer.setAttribute('aria-modal', 'true');
      drawer.setAttribute('aria-labelledby', 'performance-nav-title');
    } else {
      drawer.removeAttribute('role');
      drawer.removeAttribute('aria-modal');
      drawer.removeAttribute('aria-labelledby');
    }
  }
  if (open) {
    const selected = document.querySelector(`[data-performance-category="${state.performanceCategory}"]`);
    window.requestAnimationFrame(() => {
      if (!state.performanceNavOpen) return;
      revealPerformanceCategory(selected);
      selected?.focus({ preventScroll: true });
    });
  } else if (restoreFocus && performanceNavReturnFocus?.focus) {
    performanceNavReturnFocus.focus({ preventScroll: true });
  }
  if (!open) performanceNavReturnFocus = null;
}
function performanceNavFocusable() {
  const drawer = $('performance-nav-drawer');
  if (!drawer) return [];
  return [...drawer.querySelectorAll(
    'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
  )].filter((node) => !node.disabled && node.tabIndex !== -1 && node.getClientRects().length > 0);
}
function trapPerformanceNavFocus(event) {
  if (event.key !== 'Tab' || !state.performanceNavOpen) return;
  const focusable = performanceNavFocusable();
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement;
  if (!focusable.includes(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus({ preventScroll: true });
    return;
  }
  if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus({ preventScroll: true });
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus({ preventScroll: true });
  }
}
function togglePerformanceNav() {
  setPerformanceNavOpen(!state.performanceNavOpen);
}
function closeStream(name) {
  const entry = state.streams.get(name);
  if (entry) {
    cancelOutputRender(name);
    entry.closed = true;
    clearTimeout(entry.timer);
    if (entry.socket) entry.socket.close();
  }
  state.streams.delete(name);
}
function stream(name, path, onBatch, onStatus = () => {}) {
  closeStream(name);
  const entry = { closed: false, attempts: 0, socket: null, timer: null };
  state.streams.set(name, entry);
  const reportStatus = (text) => {
    state.connectionStatus = text;
    onStatus(typeof text === 'string' ? t(text) : text);
  };
  const connect = async () => {
    if (entry.closed || !state.token) return;
    if (name === 'events') {
      try {
        await ensureSession();
        if (entry.attempts) await refreshStatus();
      } catch {
        if (!entry.closed) entry.timer = setTimeout(connect, 5000);
        return;
      }
      if (entry.closed || !state.token) return;
    }
    const url = new URL(path, location.href);
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(url, ['olivos', `token.${state.token}`]);
    entry.socket = socket;
    socket.onopen = () => {
      const reconnected = entry.attempts > 0;
      entry.attempts = 0;
      reportStatus('connected');
      if (name === 'events' && reconnected && state.market.initialized) {
        recoverMarketTasks().catch(notifyError);
      }
    };
    socket.onmessage = (ev) => {
      if (entry.closed) return;
      try {
        const data = JSON.parse(ev.data);
        if (data.type === 'error') {
          notify(data.error, { kind: 'error' });
          return;
        }
        state.limit = data.limit || state.limit;
        onBatch(data.items || [], data.type === 'history');
      } catch (error) {
        notifyError(error);
      }
    };
    socket.onclose = () => {
      if (entry.closed) return;
      checkAuthentication();
      reportStatus('disconnected_reconnecting');
      entry.timer = setTimeout(connect, Math.min(1000 * 2 ** entry.attempts++, 15000));
    };
    socket.onerror = () => reportStatus('connection_failed');
  };
  connect();
  return entry;
}

async function login(ev, token = null, ticket = null) {
  ev?.preventDefault();
  if (state.actions.update?.authExpired || state.actions.restart?.authExpired) return;
  const generation = ++state.authGeneration;
  state.sessionRefresh = null;
  $('login-error').textContent = '';
  $('login-error').dataset.kind = 'error';
  $('login-error').setAttribute('role', 'alert');
  const submit = $('login-form').querySelector('button[type=submit]');
  submit.disabled = true;
  try {
    state.token = token ?? '';
    const loginOptions = { method: 'POST' };
    if (token !== null) {
      // 缓存凭据已放入认证头；失效时静默退回登录页。
      loginOptions.authMessage = '';
    } else if (ticket !== null) {
      // 托盘打开网页时，兑换一次性凭证。
      loginOptions.body = { ticket };
    } else {
      // 手动登录按原样提交密码，保留用户输入的空格。
      loginOptions.body = { password: $('token').value };
    }
    const result = await api('/api/login', loginOptions);
    state.token = result.browser_token;
    cachedToken(state.token);
    state.cachedLogin = cachedToken() === state.token;
    state.session = result.session;
    state.sessionCheckedAt = Date.now();
    state.schema = await api('/api/accounts/schema');
    await Promise.all([loadAccounts(), loadPlugins(), loadPluginAccounts(), loadTerminals(), refreshStatus()]);
    if (generation !== state.authGeneration) return;
    refreshUpdateSettings().catch(notifyError);
    await restorePage();
    if (generation !== state.authGeneration) return;
    $('token').value = '';
    $('login').hidden = true;
    $('loading').hidden = true;
    showWithMotion($('shell'), { durationMs: 220 });
    updateBackToTop();
    syncAllSegmentedIndicators({ immediate: true });
    if (state.page === 'logs') renderLogs();
    else if (state.page === 'terminals') renderTerminalLogs();
    startEventStream(result.cursor);
    clearInterval(state.timer);
    state.timer = setInterval(() => {
      if (!isStatusPage(state.page)) {
        checkAuthentication();
        if (state.page === 'logs') loadLogDisplay().catch(notifyError);
        // 账号页要跟着连接状态变，不能只在进入页面那一刻刷一次。
        if (state.page === 'accounts') refreshStatus().then(() => ensureSession()).catch(notifyError);
      }
      checkCachedLogin();
    }, 10000);
    clearInterval(state.dashboardTimer);
    state.dashboardTimer = setInterval(() => {
      if (isStatusPage(state.page) && !document.hidden) {
        refreshStatus().then(() => ensureSession()).catch(notifyError);
      }
    }, 3000);
    if (state.page === 'dashboard') startUptimeLoop();
  } catch (error) {
    if (error.authHandled || error.authObsolete) return;
    for (const name of [...state.streams.keys()]) closeStream(name);
    clearInterval(state.timer);
    clearInterval(state.dashboardTimer);
    stopUptimeLoop();
    state.uptimeSnapshot = null;
    state.uptimeClock = null;
    state.token = '';
    state.session = '';
    $('shell').hidden = true;
    $('login').hidden = false;
    $('login-error').textContent = localizeNetworkError(error).message;
  } finally {
    if (generation === state.authGeneration) {
      $('loading').hidden = true;
      submit.disabled = false;
    }
  }
}
async function logout() {
  const removal = closeQRCode();
  if (removal) await removal;
  const pending = api('/api/logout', {
    method: 'POST',
    body: { session: state.session },
  }).catch(() => {});
  resetLogin();
  await pending;
}
function resetLogin(message = '', kind = 'error', { keepUpdate = false, keepAction = null } = {}) {
  const keptAction = keepAction || (keepUpdate ? 'update' : null);
  const lockLogin = Boolean(keptAction);
  closeQRCode();
  closeSplitMenu();
  state.pendingAccountsReload = false;
  state.pendingAccountsRedraw = false;
  finishAccountDrag(false, false);
  revokeExportBlobUrls();
  state.selectedAccounts.clear();
  state.authGeneration++;
  state.navigationGeneration++;
  setSidebarOpen(false, { restoreFocus: false });
  setPluginPagesOpen(false, { restoreFocus: false });
  cachedToken('');
  state.cachedLogin = false;
  for (const name of [...state.streams.keys()]) closeStream(name);
  clearInterval(state.timer);
  clearInterval(state.dashboardTimer);
  stopUptimeLoop();
  state.uptimeSnapshot = null;
  state.uptimeClock = null;
  state.statistics = null;
  state.performanceStatistics = null;
  state.performanceProcesses = null;
  state.performanceProcessDetails = {};
  state.performanceProcessOpen = {};
  state.performanceProcessDetailGroups = {};
  state.token = '';
  state.session = '';
  state.sessionRefresh = null;
  state.sessionCheckedAt = 0;
  state.accounts = [];
  state.savedAccounts = [];
  state.revision = '';
  state.accountConnections = {};
  state.accountNicknames = {};
  state.accountCategory = '';
  $('account-category').value = '';
  toggleAccountSearch(false);
  state.logs = [];
  state.logMessageMode = 'op';
  state.terminalLogs = [];
  state.seenEvents.clear();
  state.dirty = false;
  setAccountOperation(false);
  syncAccountsDirtyBar();
  state.draft = null;
  state.schema = null;
  state.plugins = {};
  state.pages = [];
  state.pluginReload = null;
  state.pluginListGeneration++;
  resetPluginAccountsState();
  state.menuPrioritySaving = false;
  state.pluginSearch = '';
  if ($('plugin-search')) $('plugin-search').value = '';
  setPluginOptionsOpen(false);
  applyPluginTabUi('loaded');
  state.opk = newOpkDraft();
  const opkSearch = $('plugin-files-search');
  if (opkSearch) {
    cancelMotion(opkSearch);
    opkSearch.classList.remove('is-entering', 'is-closing');
    opkSearch.value = '';
    opkSearch.hidden = true;
  }
  $('plugin-files-search-toggle')?.setAttribute('aria-expanded', 'false');
  cancelScrollGlide($('log-output'));
  resetMarketState();
  renderOpkFiles();
  renderOpkBatch();
  state.scheduleSettings = null;
  state.scheduleRequest++;
  state.scheduleSaving = false;
  closeSelectMenu();
  renderScheduleSettings();
  state.tkBridgeSettings = null;
  state.tkBridgeRequest++;
  finishTkPreview(false);
  renderTkBridgeSettings();
  state.terminals = [];
  state.selected = null;
  state.updateSettings = null;
  state.updateAvailable = false;
  state.updateOffer = null;
  state.updateMessage = null;
  state.updateSequence = 0;
  resetSettingsState();
  for (const actionKind of Object.keys(state.actions)) {
    if (actionKind !== keptAction) clearAction(actionKind);
  }
  destroyFrames();
  $('loading').hidden = true;
  $('shell').hidden = true;
  showWithMotion($('login'), { durationMs: 220 });
  lastStatusCards = null;
  clearingNotifications = false;
  cancelMotion($('notification-list'));
  $('notification-list')?.classList.remove('is-clearing');
  lastLogAnimMeta = { viewMode: '', format: '', tailSeq: null, initialized: false };
  lastTerminalAnimMeta = { key: '', viewMode: '', initialized: false, lastLen: 0, lastSig: '' };
  lastMarketChipKeys = new Set();
  expandingMarketFilterGroupId = '';
  closeMarketMoreActions({ immediate: true });
  closeDetailsSmooth($('terminal-options'), { immediate: true });
  closeSelectMenu(false, { immediate: true });
  accountDeleteRequest = null;
  for (const dialog of document.querySelectorAll('dialog')) closeDialogSmooth(dialog, { immediate: true });
  $('account-form').reset();
  $('account-rows').replaceChildren();
  $('toast-stack').replaceChildren();
  $('token').value = '';
  $('token').disabled = lockLogin;
  $('login-error').dataset.kind = kind;
  $('login-error').setAttribute('role', kind === 'error' ? 'alert' : 'status');
  $('login-error').textContent = message;
  $('login-form').querySelector('button[type=submit]').disabled = lockLogin;
}
function checkCachedLogin() {
  if (!state.token || !state.cachedLogin) return;
  try {
    if (localStorage.getItem(tokenStorageKey) !== state.token) {
      if (!waitForUpdateAfterLogout() && !waitForRestartAfterLogout()) resetLogin();
    }
  } catch {
    // 存储暂不可用不等同于凭据失效。
  }
}
async function checkAuthentication() {
  if (!state.token || state.checkingAuth) return;
  state.checkingAuth = true;
  try {
    const status = await api('/api/status');
    restoreUpdate(status.instance?.update);
    if (state.session) await ensureSession();
  } catch {
    // 认证失败由 api 统一退出；网络中断保留登录状态。
  } finally {
    state.checkingAuth = false;
  }
}
function startEventStream(cursor) {
  stream(
    'events',
    `/ws/events?session=${encodeURIComponent(state.session)}&since=${cursor}`,
    eventBatch,
    (text) => {
      $('connection').textContent = text;
    },
  );
}
async function ensureSession(force = false) {
  if (!state.token) return;
  if (state.sessionRefresh) return state.sessionRefresh;
  if (!force && state.session && Date.now() - state.sessionCheckedAt < 60000) return;
  const pending = api('/api/session', {
    method: 'POST',
    body: { session: state.session },
  }).then((result) => {
    const changed = state.session !== result.session;
    state.session = result.session;
    state.sessionCheckedAt = Date.now();
    // 会话被回收时重新订阅；保留已有 iframe、表单和滚动状态。
    if (changed && state.streams.has('events')) startEventStream(result.cursor);
  });
  state.sessionRefresh = pending;
  try {
    await pending;
  } finally {
    if (state.sessionRefresh === pending) state.sessionRefresh = null;
  }
}
window.addEventListener('storage', (ev) => {
  if (ev.key === notificationStorageKey || ev.key === notificationClearStorageKey) {
    syncNotificationsFromStorage();
  }
  if (ev.key === tokenStorageKey || ev.key === null) checkCachedLogin();
});
window.addEventListener('focus', () => {
  checkCachedLogin();
  checkAuthentication();
});
function rememberPage() {
  const saved = { page: state.page };
  if (state.page === 'plugin-page') {
    saved.namespace = state.frameNamespace;
    saved.path = state.framePath;
    saved.external = state.externalPage;
  } else if (state.page === 'terminals' && state.selected) {
    saved.model = state.selected.model;
    saved.hash = state.selected.hash;
  }
  try {
    sessionStorage.setItem(pageStorageKey, JSON.stringify(saved));
  } catch {
    // 页面位置按标签页保存；浏览器禁用存储时仍可正常导航。
  }
}
function storedPluginTab() {
  try {
    const tab = sessionStorage.getItem(pluginTabStorageKey);
    return pluginTabIds.includes(tab) ? tab : 'loaded';
  } catch {
    return 'loaded';
  }
}
function rememberPluginTab() {
  try {
    sessionStorage.setItem(pluginTabStorageKey, state.pluginTab);
  } catch {
    // 浏览器禁用存储时标签仍在内存中切换。
  }
}
async function restorePage() {
  applyPluginTabUi(storedPluginTab());
  let saved = null;
  try {
    saved = JSON.parse(sessionStorage.getItem(pageStorageKey));
  } catch {
    // 无效或不可用的缓存回到仪表盘。
  }
  if (saved?.page === 'plugin-page') {
    if (saved.external && safeURL(saved.external.url)) return openExternalPage(saved.external);
    const page = state.pages.find((item) =>
      embeddedPluginPage(item) && item.namespace === saved.namespace && item.path === saved.path,
    );
    if (page) return openPluginPage(page);
    return navigate('plugins');
  }
  if (saved?.page === 'terminals') {
    state.selected =
      state.terminals.find(
        (item) => item.model === saved.model && item.hash === saved.hash,
      ) || null;
  }
  await navigate(Object.keys(titles).includes(saved?.page) ? saved.page : 'dashboard');
}
function setPageTitle(title) {
  // 调用方负责翻译固定标题；插件页标题属于插件内容，必须原样显示。
  $('page-title').textContent = title;
}
async function navigate(page) {
  setPluginPagesOpen(false);
  clearSidebarSwipe();
  closeSelectMenu();
  closeSplitMenu();
  const changed = page !== state.page;
  if (changed) {
    closeDialogSmooth($('update-dialog'), { immediate: true });
    finishAccountDrag(false, false);
    finishAccountDeletion(false, { immediate: true });
    closeDialogSmooth($('account-import-dialog'), { immediate: true });
    closeDialogSmooth($('account-copy-fallback-dialog'), { immediate: true });
    closeQRCode();
    closeDialogSmooth($('account-info-dialog'), { immediate: true });
    closeDialogSmooth($('account-dialog'), { immediate: true });
    closeDialogSmooth($('market-filters-dialog'), { immediate: true });
    closeDialogSmooth($('settings-confirm-dialog'), { immediate: true });
    closeMarketMoreActions({ immediate: true });
    closeDetailsSmooth($('terminal-options'), { immediate: true });
    cancelScrollGlide($('log-output'));
  }
  state.navigationGeneration++;
  if (state.sidebarOpen) setSidebarOpen(false);
  if (state.performanceNavOpen) setPerformanceNavOpen(false, { restoreFocus: false });
  setPluginOptionsOpen(false, { immediate: true });
  const prevPage = state.page;
  state.page = page;
  if (page !== 'plugins') resetOpkBatchDragState();
  syncAccountsDirtyBar();
  syncSettingsDirtyBar();
  if (page === 'themes') renderThemes({ measure: false });
  for (const node of document.querySelectorAll('.page')) {
    const hidden = node.id !== page;
    if (node.hidden === hidden) continue;
    node.hidden = hidden;
    if (hidden) node.classList.remove('is-entering');
  }
  document
    .querySelectorAll('[data-page]')
    .forEach((node) => {
      const active = node.dataset.page === page;
      node.classList.toggle('active', active);
      if (active) node.setAttribute('aria-current', 'page');
      else node.removeAttribute('aria-current');
    });
  setPageTitle(t(titles[page] || 'plugin_pages'));
  window.dispatchEvent(new CustomEvent('olivos:page-changed', { detail: { page } }));
  if (changed && prevPage) {
    restartMotionClass($(page), 'is-entering', 220);
    restartMotionClass($('page-title'), 'is-entering', 160);
  }
  if (changed) $('page-scroll').scrollTop = 0;
  updateBackToTop();
  if (changed) syncAllSegmentedIndicators({ immediate: true });
  if (page !== 'plugin-page') hideFrames();
  if (page !== 'logs') closeStream('logs');
  if (page !== 'terminals') closeStream('terminal');
  if (page !== 'plugin-page') rememberPage();
  if (page === 'dashboard') startUptimeLoop();
  else stopUptimeLoop();
  if (isStatusPage(page)) await refreshStatus();
  if (page === 'accounts') {
    if (!state.dirty) {
      if (changed) state.selectedAccounts.clear();
      await loadAccounts();
    }
    await refreshStatus();
    if (state.page === 'accounts') loadAccountNicknames().catch(notifyError);
  }
  if (page === 'plugins') {
    await Promise.all([
      loadPlugins(),
      loadPluginAccounts(),
      loadOpkFiles(),
      loadTkBridgeSettings(),
      loadScheduleSettings(),
      ...(state.pluginTab === 'market' ? [openMarketTab()] : []),
    ]);
  }
  if (page === 'logs') await openLogs();
  if (page === 'terminals') {
    await loadTerminals();
    if (state.selected) openTerminal(state.selected);
  }
  if (page === 'notifications') {
    renderNotifications();
    markNotificationsRead();
  }
  if (page === 'settings') await openSettingsPage();
}
// 版本简称标识大版本，与版本号分两行显示；横向空间不够时简称按省略号截断，
// 完整内容留在 title 上，窄屏也不会把卡片撑破。
function versionCard(status) {
  const slogan = status.version_slogan;
  const card = element('div', null, { class: 'panel card card-version' });
  card.append(element('span', 'version'));
  const number = rawElement('strong', null, { class: 'version-value' });
  renderVersionNumber(number, status);
  card.append(number);
  if (slogan) card.append(rawElement('span', slogan, { class: 'version-slogan', title: slogan }));
  return card;
}
function formatCount(value) {
  const number = Number(value);
  return (Number.isFinite(number) ? Math.max(0, number) : 0).toLocaleString(locale());
}
function formatSignedCount(value) {
  const number = Number(value);
  return Number.isFinite(number) ? String(Math.trunc(number)) : '—';
}
function formatBytes(value) {
  let number = Number(value);
  if (!Number.isFinite(number) || number <= 0) return '0 B';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let unit = 0;
  while (number >= 1024 && unit < units.length - 1) {
    number /= 1024;
    unit += 1;
  }
  return `${number.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}
function formatRate(value) {
  return `${formatBytes(value)}/s`;
}
function formatPercent(value) {
  const number = Number(value);
  return `${(Number.isFinite(number) ? Math.max(0, number) : 0).toFixed(1)}%`;
}
function formatCpuTime(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds <= 0) return '0 ms';
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds.toFixed(2)} s`;
  return t('min_s', { 0: Math.floor(seconds / 60), 1: Math.round(seconds % 60) });
}
function formatDuration(value) {
  const total = Math.max(0, Math.floor(Number(value) || 0));
  const days = Math.floor(total / 86400);
  const hours = String(Math.floor((total % 86400) / 3600)).padStart(2, '0');
  const minutes = String(Math.floor((total % 3600) / 60)).padStart(2, '0');
  const seconds = String(total % 60).padStart(2, '0');
  return days ? t('d', { 0: days, 1: hours, 2: minutes, 3: seconds }) : `${hours}:${minutes}:${seconds}`;
}
function formatDateTime(timestamp) {
  const date = new Date(Number(timestamp) * 1000);
  if (!Number.isFinite(date.getTime())) return '—';
  return date.toLocaleString(locale(), { hour12: false });
}
function formatOptionalPercent(value) {
  return value === null || value === undefined ? '—' : formatPercent(value);
}
function sampledAtText(timestamp) {
  const date = new Date(Number(timestamp) * 1000);
  if (!Number.isFinite(date.getTime())) return '';
  return t('updated_at', { 0: date.toLocaleTimeString(locale(), { hour12: false }) });
}
function metricChart(options = {}) {
  return element('div', null, {
    id: options.id,
    class: 'statistics-chart metric-card-chart',
    role: 'img',
    'aria-label': options.label || '',
  });
}
function metricCard(label, value, detail, options = {}) {
  const card = element('div', null, {
    class: options.chart ? 'metric-card metric-chart-card' : 'metric-card',
  });
  card.append(
    element('span', label, { class: 'metric-label' }),
    element('strong', value, { class: 'metric-value' }),
  );
  if (options.chart) {
    const visual = element('div', null, { class: 'metric-card-visual' });
    visual.append(metricChart(options.chart));
    card.append(visual);
  }
  card.append(element('span', detail, { class: 'metric-detail' }));
  return card;
}
function svgNode(tag, attrs = {}) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}
function clampPercent(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return 0;
  return Math.min(100, Math.max(0, number));
}
function ringMetricCard(label, percent, detail, tone = 'cpu', options = {}) {
  const value = clampPercent(percent);
  const card = element('div', null, {
    class: `metric-card metric-ring-card metric-ring-${tone}` +
      (options.chart ? ' metric-chart-card' : ''),
    'data-ring': tone,
  });
  const ring = element('div', null, {
    class: 'metric-ring',
    'data-percent': String(value),
  });
  const svg = svgNode('svg', {
    viewBox: '0 0 100 100',
    'aria-hidden': 'true',
    focusable: 'false',
  });
  svg.append(
    svgNode('circle', { class: 'metric-ring-track', cx: '50', cy: '50', r: '42' }),
    svgNode('circle', {
      class: 'metric-ring-progress',
      cx: '50',
      cy: '50',
      r: '42',
      pathLength: '100',
      'stroke-dasharray': '100',
      'stroke-dashoffset': String(100 - value),
      transform: 'rotate(-90 50 50)',
    }),
  );
  if (options.secondaryPercent !== undefined && options.secondaryPercent !== null) {
    const secondary = clampPercent(options.secondaryPercent);
    ring.dataset.secondaryPercent = String(secondary);
    svg.append(svgNode('circle', {
      class: 'metric-ring-secondary',
      cx: '50',
      cy: '50',
      r: '32',
      pathLength: '100',
      'stroke-dasharray': '100',
      'stroke-dashoffset': String(100 - secondary),
      transform: 'rotate(-90 50 50)',
    }));
  }
  ring.append(svg, element('strong', formatPercent(value), { class: 'metric-value metric-ring-value' }));
  card.append(element('span', label, { class: 'metric-label' }));
  if (options.chart) {
    const visual = element('div', null, {
      class: 'metric-card-visual metric-card-visual-overlay',
    });
    visual.append(metricChart(options.chart), ring);
    card.append(visual);
  } else {
    card.append(ring);
  }
  card.append(element('span', detail, { class: 'metric-detail' }));
  return card;
}
function formatOptionalCount(value) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? formatCount(number) : '—';
}
function formatOptionalText(value) {
  return value === null || value === undefined || value === '' ? '—' : String(value);
}
function formatLoad(value) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(2) : '—';
}
function formatCpuCores(value) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? t('cores_2', { 0: (Math.max(0, number) / 100).toFixed(2) }) : '—';
}
function formatOptionalBytes(value) {
  return value === null || value === undefined ? '—' : formatBytes(value);
}
function formatOptionalDecimal(value, digits = 2) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(digits) : '—';
}
function formatOptionalPerSecond(value, unit = 'items') {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? t('s', { 0: number.toFixed(1), 1: t(unit) }) : '—';
}
function formatOptionalLatency(value) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? `${number.toFixed(2)} ms` : '—';
}
function formatFrequency(value) {
  if (value === null || value === undefined || value === '') return '—';
  const number = Number(value);
  return Number.isFinite(number) ? `${Math.round(number)} MHz` : '—';
}
function failureRatePercent(traffic) {
  const failed = Number(traffic?.failed_per_minute);
  const events = Number(traffic?.event_per_minute);
  if (!Number.isFinite(failed) || failed <= 0) return 0;
  if (!Number.isFinite(events) || events <= 0) return 100;
  return Math.min(100, failed * 100 / events);
}
const performanceWindowLabels = {
  '1m': window.OlivOSI18N?.t('1_minute') || '1_minute',
  '5m': window.OlivOSI18N?.t('5_minutes') || '5_minutes',
  '15m': window.OlivOSI18N?.t('15_minutes') || '15_minutes',
  '1h': window.OlivOSI18N?.t('1_hour') || '1_hour',
  '6h': window.OlivOSI18N?.t('6_hours') || '6_hours',
  '24h': window.OlivOSI18N?.t('24_hours') || '24_hours',
};
const performanceWindowKeys = ['1m', '5m', '15m', '1h', '6h', '24h'];
const performanceWindowUsesDate = new Set(['6h', '24h']);
function trafficWindowHistory(windowData) {
  const timestamps = Array.isArray(windowData?.timestamps) ? windowData.timestamps : [];
  return timestamps.map((timestamp, index) => ({
    ts: timestamp,
    inbound: windowData.inbound?.[index] || 0,
    outbound: windowData.outbound?.[index] || 0,
    events: windowData.events?.[index] || 0,
    failed: windowData.failed?.[index] || 0,
  }));
}
function tcpStatesText(states) {
  if (!states || typeof states !== 'object') return '—';
  const items = Object.entries(states)
    .filter(([, count]) => Number.isFinite(Number(count)))
    .sort((left, right) => Number(right[1]) - Number(left[1]));
  return items.length
    ? items.map(([state, count]) => `${state} ${formatCount(count)}`).join(' · ')
    : '—';
}
function trafficBucketValues(traffic, key, history = null) {
  const source = Array.isArray(history) ? history : (traffic?.history || []);
  return source.map((item) => {
    const number = Number(item?.[key]);
    return Number.isFinite(number) ? Math.max(0, number) : 0;
  });
}
function formatBucketInterval(seconds) {
  const number = Number(seconds);
  if (!Number.isFinite(number) || number <= 0) return '';
  if (number < 60) return t('s_3', { 0: Math.round(number) });
  const minutes = number / 60;
  return t('min', { 0: Number.isInteger(minutes) ? minutes : minutes.toFixed(1) });
}
function formatTrafficBucket(value, intervalSeconds = null) {
  const count = t('text', { 0: formatCount(value) });
  const interval = formatBucketInterval(intervalSeconds);
  return interval ? `${count} / ${interval}` : count;
}
function chartTimeText(timestamp, slotFromRight, options = {}) {
  if (timestamp !== null && timestamp !== undefined) {
    const date = new Date(Number(timestamp) * 1000);
    if (Number.isFinite(date.getTime())) {
      if (options.includeDate) {
        return date.toLocaleString(locale(), {
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          hour12: false,
        });
      }
      return date.toLocaleTimeString(locale(), { hour12: false });
    }
  }
  return t('sample_from_the_end', { 0: slotFromRight });
}
function setMetrics(container, items) {
  container.replaceChildren(...items.map(([label, value, detail, options = {}]) => (
    options.ring
      ? ringMetricCard(label, value, detail, options.tone, options)
      : metricCard(label, value, detail, options)
  )));
}
const chartHoverState = new WeakMap();
// 性能序列的空桶沿用相邻有效值，不用 0 伪造数据；流量计数序列仍按 0 补空桶。
function resampleTrendValues(values, capacity, { zeroPadding = false } = {}) {
  const size = Math.max(2, Math.floor(Number(capacity)) || 2);
  const recent = (Array.isArray(values) ? values : []).slice(-size);
  const numeric = recent.map((value) => {
    if (value === null || value === undefined || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? Math.max(0, number) : null;
  });
  const rawValues = new Array(Math.max(0, size - numeric.length)).fill(null).concat(numeric);
  const actual = rawValues.map((value) => value !== null);
  if (zeroPadding) {
    return {
      values: rawValues.map((value) => (value === null ? 0 : value)),
      actual,
      rawValues,
      hasData: actual.some(Boolean),
    };
  }
  const filled = rawValues.slice();
  const firstIndex = actual.indexOf(true);
  if (firstIndex >= 0) {
    let last = rawValues[firstIndex];
    for (let index = 0; index < filled.length; index += 1) {
      if (rawValues[index] !== null) last = rawValues[index];
      else filled[index] = last;
    }
  }
  return {values: filled, actual, rawValues, hasData: firstIndex >= 0};
}
function renderTrend(container, series, fixedMaximum = null, capacity = null, options = {}) {
  if (!container) return;
  const width = 100;
  const height = 40;
  const padding = 2;
  const plotWidth = width;
  const plotHeight = height - padding * 2;
  const rawSeries = (series || []).map((item) => ({
    className: item.className || '',
    legendClass: item.legendClass || '',
    label: item.label || '',
    percentage: item.percentage === true,
    zeroPadding: item.zeroPadding === true,
    formatValue: typeof item.formatValue === 'function' ? item.formatValue : formatCount,
    values: Array.isArray(item.values) ? item.values : [],
  }));
  const maxLength = rawSeries.reduce((maximum, item) => Math.max(maximum, item.values.length), 0);
  const requestedCapacity = Number(capacity);
  const effectiveCapacity = Number.isFinite(requestedCapacity)
    ? Math.max(2, Math.floor(requestedCapacity))
    : Math.max(2, maxLength);
  const sourceTimestamps = Array.isArray(options.timestamps) ? options.timestamps : [];
  const timestampPadding = Math.max(0, effectiveCapacity - sourceTimestamps.length);
  const timestamps = new Array(timestampPadding).fill(null)
    .concat(sourceTimestamps.slice(-effectiveCapacity));
  const cleaned = rawSeries.map((item) => ({
    ...item,
    ...resampleTrendValues(item.values, effectiveCapacity, {
      zeroPadding: item.zeroPadding,
    }),
  }));
  const allValues = cleaned.flatMap((item) => item.values)
    .filter((value) => value !== null);
  const hasPercentageSeries = cleaned.some((item) => item.percentage);
  const fixed = fixedMaximum === null ? null : Math.max(1, Number(fixedMaximum) || 1);
  const maximum = fixed !== null
    ? fixed
    : (hasPercentageSeries ? 100 : Math.max(1, ...allValues));
  const logarithmic = options.scale === 'log';
  const scaleValue = (value) => (
    logarithmic ? Math.log10(1 + Math.max(0, value)) : value
  );
  const scaleMaximum = Math.max(Number.EPSILON, scaleValue(maximum));
  const seriesMaximum = (item) => {
    if (item.percentage) return 100;
    if (hasPercentageSeries) return Math.max(1, ...item.values);
    return maximum;
  };
  const seriesScaleMaximum = (item) => (
    Math.max(Number.EPSILON, scaleValue(seriesMaximum(item)))
  );
  // 刻线使用固定参考量程，仅用于区分线性与对数标尺，不随数据最大值变化。
  const gridReferenceMaximum = 100;
  const gridScaleMaximum = Math.max(Number.EPSILON, scaleValue(gridReferenceMaximum));
  const svg = svgNode('svg', {
    viewBox: `0 0 ${width} ${height}`,
    preserveAspectRatio: 'none',
    'aria-hidden': 'true',
  });
  svg.dataset.capacity = String(effectiveCapacity);
  svg.dataset.samples = String(effectiveCapacity);
  svg.dataset.seriesCount = String(cleaned.length);
  svg.dataset.scale = logarithmic ? 'log' : 'linear';
  svg.dataset.maximum = String(maximum);
  const defs = svgNode('defs');
  svg.append(defs);
  const denominator = Math.max(1, effectiveCapacity - 1);
  const xForIndex = (index) => plotWidth * (index / denominator);
  const yForValue = (value, itemScaleMaximum = scaleMaximum) => (
    height - padding - plotHeight * Math.min(1, scaleValue(value) / itemScaleMaximum)
  );
  for (const ratio of [0, 0.25, 0.5, 0.75, 1]) {
    const value = gridReferenceMaximum * ratio;
    const y = height - padding - plotHeight * Math.min(1, scaleValue(value) / gridScaleMaximum);
    const gridline = svgNode('line', {
      class: 'chart-grid',
      x1: '0',
      x2: String(width),
      y1: String(y),
      y2: String(y),
    });
    gridline.dataset.gridRatio = String(ratio);
    gridline.dataset.gridValue = String(value);
    svg.append(gridline);
  }
  for (const [index, item] of cleaned.entries()) {
    if (!item.hasData && !item.zeroPadding) continue;
    const itemScaleMaximum = seriesScaleMaximum(item);
    const points = item.values.map((value, index) => (
      `${xForIndex(index).toFixed(2)},${yForValue(value, itemScaleMaximum).toFixed(2)}`
    ));
    if (options.area) {
      const gradientId = `${container.id || 'trend'}-area-${index}`;
      const gradient = svgNode('linearGradient', {
        id: gradientId,
        x1: '0',
        y1: '0',
        x2: '0',
        y2: '1',
        class: `chart-gradient ${item.className.replace(/^chart-series-/, 'chart-gradient-')}`,
      });
      gradient.append(
        svgNode('stop', { offset: '0%', class: 'chart-gradient-stop chart-gradient-start' }),
        svgNode('stop', { offset: '100%', class: 'chart-gradient-stop chart-gradient-end' }),
      );
      defs.append(gradient);
      const baseline = height - padding;
      const areaPoints = [
        `${xForIndex(0).toFixed(2)},${baseline}`,
        ...points,
        `${xForIndex(item.values.length - 1).toFixed(2)},${baseline}`,
      ];
      const area = svgNode('path', {
        class: 'chart-area',
        d: `M ${areaPoints.join(' L ')} Z`,
        fill: `url(#${gradientId})`,
      });
      area.dataset.series = item.className;
      svg.append(area);
    }
    const polyline = svgNode('polyline', {
      class: `chart-series ${item.className}`,
      points: points.join(' '),
    });
    polyline.dataset.series = item.className;
    polyline.dataset.maximum = String(seriesMaximum(item));
    polyline.dataset.percentage = item.percentage ? 'true' : 'false';
    polyline.dataset.scale = logarithmic ? 'log' : 'linear';
    svg.append(polyline);
  }
  const cursor = svgNode('line', {
    class: 'chart-cursor',
    x1: '0',
    x2: '0',
    y1: String(padding),
    y2: String(height - padding),
  });
  cursor.style.display = 'none';
  svg.append(cursor);
  const tooltip = element('div', null, {
    class: 'chart-tooltip',
    'aria-hidden': 'true',
  });
  tooltip.hidden = true;
  container.replaceChildren(svg, tooltip);

  function hideHover() {
    cursor.style.display = 'none';
    tooltip.hidden = true;
    tooltip.replaceChildren();
  }
  function positionTooltip(x) {
    const ratio = x / width;
    if (ratio < 0.24) {
      tooltip.style.left = '4px';
      tooltip.style.right = 'auto';
      tooltip.style.transform = 'none';
    } else if (ratio > 0.76) {
      tooltip.style.left = 'auto';
      tooltip.style.right = '4px';
      tooltip.style.transform = 'none';
    } else {
      tooltip.style.left = `${(ratio * 100).toFixed(2)}%`;
      tooltip.style.right = 'auto';
      tooltip.style.transform = 'translateX(-50%)';
    }
  }
  function showHover(index) {
    const slot = Math.max(0, Math.min(effectiveCapacity - 1, Math.floor(index)));
    const x = xForIndex(slot);
    cursor.setAttribute('x1', String(x));
    cursor.setAttribute('x2', String(x));
    cursor.style.display = '';
    const hasData = cleaned.some((item) => item.actual[slot]);
    tooltip.replaceChildren();
    if (hasData) {
      tooltip.append(element('span', chartTimeText(
        timestamps[slot], effectiveCapacity - slot,
        { includeDate: options.includeDate === true },
      ), {
        class: 'chart-tooltip-time',
      }));
      for (const item of cleaned) {
        const row = element('div', null, { class: 'chart-tooltip-row' });
        const dot = element('i', null, {
          class: `legend-dot ${item.legendClass}`.trim(),
        });
        const value = item.actual[slot] ? item.formatValue(item.rawValues[slot]) : '—';
        row.append(
          dot,
          element('span', item.label, { class: 'chart-tooltip-label' }),
          element('strong', value, { class: 'chart-tooltip-value' }),
        );
        tooltip.append(row);
      }
    } else {
      tooltip.append(element('span', 'no_history_samples', { class: 'chart-tooltip-empty' }));
    }
    positionTooltip(x);
    tooltip.hidden = false;
  }
  function slotFromEvent(event) {
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return null;
    const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const plotRatio = Math.max(0, Math.min(1, (ratio * width) / plotWidth));
    return Math.round(plotRatio * (effectiveCapacity - 1));
  }
  function handlePointer(event) {
    const slot = slotFromEvent(event);
    if (slot === null) return;
    chartHoverState.set(container, slot);
    showHover(slot);
  }
  container.onpointerenter = handlePointer;
  container.onpointermove = handlePointer;
  container.onpointerleave = () => {
    chartHoverState.delete(container);
    hideHover();
  };
  const previous = chartHoverState.get(container);
  if (previous !== undefined && container.matches(':hover')) showHover(previous);
  else if (!container.matches(':hover')) {
    chartHoverState.delete(container);
    hideHover();
  }
}
function showStatisticsUnavailable(reason) {
  state.statistics = null;
  state.statisticsReason = reason || '';
  $('statistics-content').hidden = true;
  $('statistics-note').hidden = false;
  $('statistics-note').textContent = reason === 'statistics_warming_up'
    ? t('monitoring_is_starting_retrying_automatically')
    : t('performance_and_traffic_statistics_are');
  $('statistics-sampled').textContent = '';
}
function renderStatistics(data) {
  if (!data?.available || !data.performance || !data.traffic) {
    showStatisticsUnavailable(data?.reason);
    return;
  }
  state.statistics = data;
  $('statistics-content').hidden = false;
  $('statistics-note').hidden = true;
  $('statistics-note').textContent = '';
  $('statistics-sampled').textContent = sampledAtText(data.sampled_at);

  const performance = data.performance;
  const traffic = data.traffic;
  const cpu = performance.cpu || {};
  const memory = performance.memory || {};
  const disk = performance.disk || {};
  const network = performance.network || {};
  const process = performance.process || {};
  const diskDetail = [
    `${formatBytes(disk.used)} / ${formatBytes(disk.total)}`,
    Number.isFinite(Number(disk.volume_count)) && Number(disk.volume_count) > 0
      ? t('volumes_4', { 0: formatCount(disk.volume_count) })
      : '',
    t('read_write', { 0: formatRate(disk.read_bps), 1: formatRate(disk.write_bps) }),
  ].filter(Boolean).join(' · ');
  const loadValue = formatLoad(cpu.load_1);
  const load = loadValue === '—' ? '' : t('load_2', { 0: loadValue });
  const threadDetail = process.threads === null || process.threads === undefined
    ? t('threads_3')
    : t('threads_2', { 0: formatCount(process.threads) });
  const cpuCount = Number(cpu.count);
  const processCpuValue = Number(process.cpu_percent);
  const processCpuShare = process.cpu_percent !== null && process.cpu_percent !== undefined &&
    Number.isFinite(cpuCount) && cpuCount > 0 && Number.isFinite(processCpuValue)
    ? Math.max(0, processCpuValue) / cpuCount
    : null;
  const processCpu = process.cpu_percent === null || process.cpu_percent === undefined
    ? ''
    : ` · ${formatCpuCores(processCpuValue)}`;
  const cpuDetail = t('logical_cores', {
    0: formatCount(cpu.count), 1: load,
  }) + t('olivos_processes_2', {
    0: formatOptionalCount(process.count), 1: threadDetail, 2: processCpu,
  });
  const memoryTotal = Number(memory.total);
  const processMemoryPercent = Number.isFinite(memoryTotal) && memoryTotal > 0
    ? Math.max(0, Number(process.rss) || 0) * 100 / memoryTotal
    : 0;
  const memoryDetail = `${formatBytes(memory.used)} / ${formatBytes(memory.total)} | ` +
    t('olivos', { 0: formatBytes(process.rss), 1: formatPercent(processMemoryPercent) });
  setMetrics($('performance-metrics'), [
    ['CPU', cpu.percent, cpuDetail, {
      ring: true, tone: 'cpu', secondaryPercent: processCpuShare,
      chart: { id: 'dashboard-cpu-chart', label: 'cpu_usage_trend' },
    }],
    ['memory', memory.percent, memoryDetail, {
      ring: true, tone: 'memory', secondaryPercent: processMemoryPercent,
      chart: { id: 'dashboard-memory-chart', label: 'memory_usage_trend' },
    }],
    ['disk', disk.percent, diskDetail, {
      ring: true, tone: 'disk',
      chart: { id: 'dashboard-disk-chart', label: 'disk_read_write_rate_trend' },
    }],
    ['network', `↓ ${formatRate(network.recv_bps)} · ↑ ${formatRate(network.sent_bps)}`,
      t('down_pkt_s_up_pkt_s', {
        0: formatCount(network.packets_recv_per_second),
        1: formatCount(network.packets_sent_per_second),
      }), {
        chart: { id: 'dashboard-network-chart', label: 'network_downlink_and_uplink_trends' },
      }],
    ['messages_2',
      t('min_min', {
        0: formatCount(traffic.inbound_per_minute),
        1: formatCount(traffic.outbound_per_minute),
      }),
      t('total_in_out', {
        0: formatCount(traffic.inbound_total), 1: formatCount(traffic.outbound_total),
      }), {
        chart: { id: 'dashboard-traffic-chart', label: 'message_flow_trend' },
      }],
    ['failures', t('min_2', { 0: formatCount(traffic.failed_per_minute) }),
      t('total_2', { 0: formatCount(traffic.failed_total) }), {
        chart: { id: 'dashboard-failure-chart', label: 'failure_trend' },
      }],
  ]);
  const history = performance.history || {};
  renderTrend($('dashboard-cpu-chart'), [
    {
      className: 'chart-series-cpu', legendClass: 'legend-cpu', label: 'cpu_usage',
      formatValue: formatPercent, values: history.cpu_percent || [], percentage: true,
    },
  ], 100, history.capacity, { timestamps: history.timestamps || [], area: true });
  renderTrend($('dashboard-memory-chart'), [
    {
      className: 'chart-series-memory', legendClass: 'legend-memory', label: 'memory_usage',
      formatValue: formatPercent, values: history.memory_percent || [], percentage: true,
    },
  ], 100, history.capacity, { timestamps: history.timestamps || [], area: true });
  renderTrend($('dashboard-disk-chart'), [
    {
      className: 'chart-series-disk-read', legendClass: 'legend-disk-read', label: 'read',
      formatValue: formatRate, values: history.disk_read_bps || [],
    },
    {
      className: 'chart-series-disk-write', legendClass: 'legend-disk-write', label: 'write',
      formatValue: formatRate, values: history.disk_write_bps || [],
    },
  ], null, history.capacity, {
    timestamps: history.timestamps || [], area: true, scale: 'log',
  });
  renderTrend($('dashboard-network-chart'), [
    {
      className: 'chart-series-network-down', legendClass: 'legend-network-down', label: 'network_downlink',
      formatValue: formatRate, values: history.network_recv_bps || [],
    },
    {
      className: 'chart-series-network-up', legendClass: 'legend-network-up', label: 'network_uplink',
      formatValue: formatRate, values: history.network_sent_bps || [],
    },
  ], null, history.capacity, {
    timestamps: history.timestamps || [], area: true, scale: 'log',
  });
  const trafficHistory = traffic.history || [];
  renderTrend($('dashboard-traffic-chart'), [
    {
      className: 'chart-series-inbound', legendClass: 'legend-inbound', label: 'in',
      formatValue: formatTrafficBucket, zeroPadding: true,
      values: trafficBucketValues(traffic, 'inbound'),
    },
    {
      className: 'chart-series-outbound', legendClass: 'legend-outbound', label: 'out',
      formatValue: formatTrafficBucket, zeroPadding: true,
      values: trafficBucketValues(traffic, 'outbound'),
    },
  ], null, traffic.history_capacity, {
    timestamps: trafficHistory.map((item) => item.ts),
    area: true,
  });
  renderTrend($('dashboard-failure-chart'), [
    {
      className: 'chart-series-failed', legendClass: 'legend-failed', label: 'failed',
      formatValue: formatTrafficBucket, zeroPadding: true,
      values: trafficBucketValues(traffic, 'failed'),
    },
  ], null, traffic.history_capacity, {
    timestamps: trafficHistory.map((item) => item.ts),
    area: true,
  });
}
function setPerformanceReadout(id, text) {
  const node = $(id);
  if (node) node.textContent = text;
}
const performanceCategories = [
  'overview', 'cpu', 'memory', 'disk', 'network', 'traffic', 'processes',
];
function setPerformanceSummary(category, value) {
  document.querySelectorAll(`[data-performance-summary="${category}"]`).forEach((node) => {
    node.textContent = value;
  });
}
function setPerformanceStat(name, value) {
  document.querySelectorAll(`[data-performance-stat="${name}"]`).forEach((node) => {
    node.textContent = value;
  });
}
function syncPerformanceWindowControls(data) {
  const performanceWindows = data?.performance?.windows || {};
  const trafficWindows = data?.traffic?.windows || {};
  document.querySelectorAll('[data-performance-window]').forEach((button) => {
    const key = button.dataset.performanceWindow;
    const available = Boolean(performanceWindows[key] || trafficWindows[key]);
    const active = key === state.performanceWindow;
    button.disabled = !available;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
  syncSegmentedIndicator($('performance-window-switch'));
}
function renderPerformanceCores(values) {
  const container = $('performance-cpu-cores');
  if (!container) return;
  const rows = Array.isArray(values) ? values : [];
  if (!rows.length) {
    container.replaceChildren(element('p', 'per_core_usage_is_not_available_on_this_platform', {
      class: 'performance-list-empty',
    }));
    return;
  }
  container.replaceChildren(...rows.map((value, index) => {
    const percent = clampPercent(value);
    const item = element('div', null, { class: 'performance-core-item', role: 'listitem' });
    const head = element('div', null, { class: 'performance-core-head' });
    head.append(
      element('span', t('core', { 0: index + 1 }), { class: 'performance-core-name' }),
      element('span', formatPercent(percent), { class: 'performance-core-value' }),
    );
    const meter = element('div', null, { class: 'performance-meter', 'aria-hidden': 'true' });
    const fill = element('div', null, { class: 'performance-meter-fill' });
    fill.style.width = `${percent}%`;
    meter.append(fill);
    item.append(head, meter);
    return item;
  }));
}
function renderPerformanceVolumes(volumes) {
  const container = $('performance-disk-volumes');
  if (!container) return;
  const rows = Array.isArray(volumes) ? volumes : [];
  if (!rows.length) {
    container.replaceChildren(element('p', 'no_volume_information_available', {
      class: 'performance-list-empty',
    }));
    return;
  }
  container.replaceChildren(...rows.map((volume) => {
    const percent = clampPercent(volume?.percent);
    const total = Math.max(0, Number(volume?.total) || 0);
    const used = Math.max(0, Number(volume?.used) || 0);
    const name = volume?.mountpoint || volume?.device || 'volumes_2';
    const item = element('div', null, { class: 'performance-volume-item' });
    const head = element('div', null, { class: 'performance-volume-head' });
    head.append(
      rawElement('span', name, { class: 'performance-volume-name', title: name }),
      element('span', formatPercent(percent), { class: 'performance-volume-value' }),
    );
    const meter = element('div', null, { class: 'performance-meter', 'aria-hidden': 'true' });
    const fill = element('div', null, { class: 'performance-meter-fill' });
    fill.style.width = `${percent}%`;
    meter.append(fill);
    const device = volume?.device && volume.device !== name ? ` · ${volume.device}` : '';
    item.append(
      head,
      meter,
      element('div',
        t('free_2', {
          0: formatBytes(used), 1: formatBytes(total),
          2: formatBytes(Math.max(0, total - used)),
        }) + device,
        { class: 'performance-volume-meta' }),
    );
    return item;
  }));
}
function renderPerformanceInterfaces(interfaces) {
  const container = $('performance-network-interfaces');
  if (!container) return;
  const rows = Array.isArray(interfaces) ? interfaces.slice(0, 16) : [];
  if (!rows.length) {
    container.replaceChildren(element('p', 'no_network_interface_throughput_data_available', {
      class: 'performance-list-empty',
    }));
    return;
  }
  container.replaceChildren(...rows.map((networkInterface) => {
    const name = networkInterface?.name || 'network_interface';
    const item = element('div', null, { class: 'performance-interface-item' });
    const head = element('div', null, { class: 'performance-interface-head' });
    head.append(
      rawElement('span', name, { class: 'performance-interface-name', title: name }),
      element('span',
        `↓ ${formatRate(networkInterface?.recv_bps)} · ↑ ${formatRate(networkInterface?.sent_bps)}`,
        { class: 'performance-interface-value' }),
    );
    const details = [];
    if (networkInterface?.errin_per_second !== null || networkInterface?.errout_per_second !== null) {
      details.push(t('errors_in_out_2', {
        0: formatOptionalPerSecond(networkInterface?.errin_per_second),
        1: formatOptionalPerSecond(networkInterface?.errout_per_second),
      }));
    }
    if (networkInterface?.dropin_per_second !== null || networkInterface?.dropout_per_second !== null) {
      details.push(t('drops_in_out_2', {
        0: formatOptionalPerSecond(networkInterface?.dropin_per_second),
        1: formatOptionalPerSecond(networkInterface?.dropout_per_second),
      }));
    }
    if (details.length) {
      item.append(element('div', details.join(' · '), { class: 'performance-interface-meta' }));
    }
    item.prepend(head);
    return item;
  }));
}
function syncPerformanceFactGrids() {
  for (const grid of document.querySelectorAll('.performance-fact-grid')) {
    for (const child of [...grid.children]) {
      if (child.classList.contains('performance-fact-empty')) child.remove();
    }
    const columns = Math.max(
      1,
      Number(getComputedStyle(grid).getPropertyValue('--performance-fact-columns')) || 3,
    );
    const count = [...grid.children].filter(
      (child) => child.classList.contains('performance-fact') && !child.hidden,
    ).length;
    const missing = (columns - (count % columns)) % columns;
    for (let index = 0; index < missing; index += 1) {
      grid.append(element('div', null, {
        class: 'performance-fact performance-fact-empty',
        'aria-hidden': 'true',
      }));
    }
  }
}
let performanceFactSyncFrame = null;
function schedulePerformanceFactGridSync() {
  if (performanceFactSyncFrame !== null) {
    cancelAnimationFrame(performanceFactSyncFrame);
  }
  performanceFactSyncFrame = requestAnimationFrame(() => {
    performanceFactSyncFrame = null;
    syncPerformanceFactGrids();
  });
}
function revealPerformanceCategory(button) {
  if (!button) return;
  const categories = button.closest('.performance-categories');
  if (!categories ||
      (categories.scrollWidth <= categories.clientWidth &&
       categories.scrollHeight <= categories.clientHeight)) {
    return;
  }
  const behavior = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    ? 'auto' : 'smooth';
  button.scrollIntoView({block: 'nearest', inline: 'nearest', behavior});
}
function setPerformanceCategory(category, { refreshProcesses = false, reveal = false } = {}) {
  const selected = performanceCategories.includes(category) ? category : 'overview';
  const previous = state.performanceCategory;
  state.performanceCategory = selected;
  document.querySelectorAll('[data-performance-category]').forEach((button) => {
    const active = button.dataset.performanceCategory === selected;
    button.classList.toggle('active', active);
    button.setAttribute('aria-selected', active ? 'true' : 'false');
    button.tabIndex = active ? 0 : -1;
  });
  const activeButton = document.querySelector(`[data-performance-category="${selected}"]`);
  const current = $('performance-nav-current');
  if (current) {
    current.textContent =
      activeButton?.querySelector('.performance-category-name')?.textContent || selected;
  }
  if (reveal) revealPerformanceCategory(activeButton);
  document.querySelectorAll('[data-performance-view]').forEach((view) => {
    view.hidden = view.dataset.performanceView !== selected;
    if (view.hidden) view.classList.remove('is-entering');
  });
  if (previous !== selected) {
    restartMotionClass(document.querySelector(`[data-performance-view="${selected}"]`), 'is-entering', 200);
  }
  if (selected === 'processes') {
    if (previous !== selected) renderProcessTree(state.performanceProcesses);
    if (refreshProcesses) refreshPerformanceProcesses().catch(notifyError);
  }
}
const threadStateLabels = {
  R: 'running', S: 'sleeping', D: 'uninterruptible', Z: 'zombie', T: 'stopped', t: 'tracing_stop',
  X: 'exited', I: 'free', K: 'kernel', W: 'swap_out', P: 'parked',
};
const processMemoryLabels = {
  rss: 'RSS', vms: 'VMS', shared: 'shared', text: 'code', lib: 'library', data: 'data',
  dirty: 'dirty_pages', uss: 'private_2', pss: 'proportional', swap: 'swap', private: 'private_3',
  peak_wset: 'peak_working_set', wset: 'working_set', peak_paged_pool: 'peak_paged_pool',
  paged_pool: 'paged_pool', peak_nonpaged_pool: 'peak_non_paged_pool', nonpaged_pool: 'non_paged_pool',
  pagefile: 'page_file', peak_pagefile: 'peak_page_file', num_page_faults: 'page_faults',
  pfaults: 'page_faults', pageins: 'pages_in',
};
const processMemoryByteKeys = new Set([
  'rss', 'vms', 'shared', 'text', 'lib', 'data', 'dirty', 'uss', 'pss', 'swap',
  'private', 'peak_wset', 'wset', 'peak_paged_pool', 'paged_pool',
  'peak_nonpaged_pool', 'nonpaged_pool', 'pagefile', 'peak_pagefile',
]);
function processDetailKey(process) {
  const createTime = Number(process && process.create_time);
  return `${process.pid}:${Number.isFinite(createTime) ? createTime.toFixed(3) : '0.000'}`;
}
function processFact(label, value) {
  const fact = element('span', null, { class: 'process-fact' });
  fact.append(
    element('span', label, { class: 'process-fact-label' }),
    rawElement('span', value, { class: 'process-fact-value' }),
  );
  return fact;
}
function processCommand(label, value) {
  const row = element('div', null, { class: 'process-command' });
  row.append(
    element('span', label, { class: 'process-command-label' }),
    rawElement('span', value || '—', { class: 'process-command-value' }),
  );
  return row;
}
function formatAffinity(value) {
  if (!Array.isArray(value) || !value.length) return '—';
  const numbers = [...new Set(value.map((item) => Number(item)).filter(Number.isFinite))]
    .sort((left, right) => left - right);
  if (!numbers.length) return '—';
  const ranges = [];
  let start = numbers[0];
  let end = start;
  for (const number of numbers.slice(1)) {
    if (number === end + 1) {
      end = number;
      continue;
    }
    ranges.push(start === end ? String(start) : `${start}-${end}`);
    start = number;
    end = number;
  }
  ranges.push(start === end ? String(start) : `${start}-${end}`);
  return t('text_2', { 0: ranges.join(', '), 1: numbers.length });
}
function formatContextSwitches(value) {
  if (!value) return '—';
  return t('voluntary_involuntary', {
    0: formatCount(value.voluntary), 1: formatCount(value.involuntary),
  });
}
function formatIoCounters(value) {
  if (!value) return '—';
  const parts = [];
  if (value.read_bytes !== undefined) {
    parts.push(t('read_times', {
      0: formatBytes(value.read_bytes), 1: formatCount(value.read_count),
    }));
  }
  if (value.write_bytes !== undefined) {
    parts.push(t('write_times', {
      0: formatBytes(value.write_bytes), 1: formatCount(value.write_count),
    }));
  }
  if (value.other_bytes !== undefined) {
    parts.push(t('other_times', {
      0: formatBytes(value.other_bytes), 1: formatCount(value.other_count),
    }));
  }
  return parts.length ? parts.join(' · ') : '—';
}
function formatIoPriority(value) {
  if (!value || value.class === null || value.class === undefined) return '—';
  return value.value === null || value.value === undefined
    ? t('level', { 0: value.class }) : t('level_2', { 0: value.class, 1: value.value });
}
function processThreadKey(thread) {
  const id = thread && thread.id !== null && thread.id !== undefined ? thread.id : '?';
  const start = thread && thread.start_time !== null && thread.start_time !== undefined
    ? thread.start_time : '';
  return `${id}:${start}`;
}
function processThreadElement(thread) {
  const row = element('li', null, {
    class: 'process-thread',
    'data-thread-key': processThreadKey(thread),
  });
  const names = [];
  if (thread.name) names.push(thread.name);
  if (thread.python_name && thread.python_name !== thread.name) names.push(thread.python_name);
  const name = names.length ? ` · ${names.join(' / ')}` : '';
  row.append(element('span', t('thread', { 0: formatCount(thread.id), 1: name }), {
    class: 'process-thread-id',
  }));
  if (thread.state) {
    row.append(element('span', threadStateLabels[thread.state] || thread.state, {
      class: 'process-thread-state',
      title: t('state', { 0: thread.state }),
    }));
  }
  const meta = [];
  if (thread.cpu_percent !== null && thread.cpu_percent !== undefined) {
    meta.push(`CPU ${formatPercent(thread.cpu_percent)}`);
  }
  meta.push(t('user_2', { 0: formatCpuTime(thread.user) }));
  meta.push(t('kernel_2', { 0: formatCpuTime(thread.system) }));
  if (thread.priority !== null && thread.priority !== undefined) {
    meta.push(t('priority_2', { 0: formatSignedCount(thread.priority) }));
  }
  if (thread.nice !== null && thread.nice !== undefined) {
    meta.push(`Nice ${formatSignedCount(thread.nice)}`);
  }
  if (thread.processor !== null && thread.processor !== undefined) {
    meta.push(t('processor', { 0: formatCount(thread.processor) }));
  }
  if (thread.ctx_switches) meta.push(t('switches', { 0: formatContextSwitches(thread.ctx_switches) }));
  if (thread.wchan) meta.push(t('waiting', { 0: thread.wchan }));
  if (thread.start_time !== null && thread.start_time !== undefined) {
    meta.push(t('started_2', { 0: formatDateTime(thread.start_time) }));
  }
  if (thread.start_module) meta.push(t('start', { 0: thread.start_module }));
  row.append(rawElement('span', meta.join(' · '), { class: 'process-thread-cpu' }));
  return row;
}
function processNodeElement(process, level, rootPid, sampledAt) {
  const processKey = processDetailKey(process);
  const node = element('li', null, {
    class: 'process-node',
    role: 'treeitem',
    'aria-level': String(level),
    'data-process-key': processKey,
  });
  const branch = element('details', null, {
    class: 'process-branch',
    'data-process-branch': processKey,
  });
  const branchOpen = state.performanceProcessOpen[processKey];
  branch.open = branchOpen === undefined ? true : Boolean(branchOpen);
  branch.addEventListener('toggle', () => {
    state.performanceProcessOpen[processKey] = branch.open;
  });
  const row = element('summary', null, { class: 'process-row' });
  row.append(rawElement('span', process.name || `PID ${formatCount(process.pid)}`, {
    class: 'process-name',
  }));
  if (process.pid === rootPid) {
    row.append(element('span', 'olivos_main_process', { class: 'process-root-badge' }));
  }
  row.append(element('span', `PID ${formatCount(process.pid)}`, { class: 'process-pid' }));
  const meta = [
    process.status || '',
    process.thread_count === null || process.thread_count === undefined
      ? t('threads_4')
      : t('threads_2', { 0: formatCount(process.thread_count) }),
    `CPU ${formatPercent(process.cpu_percent)}`,
    t('memory_2', { 0: formatBytes(process.memory_rss) }),
  ].filter(Boolean);
  if (process.memory_percent !== null && process.memory_percent !== undefined) {
    meta.push(t('memory_share_2', { 0: formatPercent(process.memory_percent) }));
  }
  if (process.handles !== null && process.handles !== undefined) {
    meta.push(t('handles_3', { 0: formatCount(process.handles) }));
  }
  if (process.num_fds !== null && process.num_fds !== undefined) {
    meta.push(t('file_descriptors_2', { 0: formatCount(process.num_fds) }));
  }
  row.append(rawElement('span', meta.join(' · '), { class: 'process-meta' }));
  const body = element('div', null, { class: 'process-body' });
  const facts = element('div', null, {
    class: 'process-facts',
    'data-process-section': 'facts',
  });
  const createTime = Number(process.create_time);
  const uptime = Number.isFinite(createTime) ? Math.max(0, Number(sampledAt) - createTime) : 0;
  facts.append(
    processFact('parent_process', process.ppid ? formatCount(process.ppid) : '—'),
    processFact('user', process.username || '—'),
    processFact('started', formatDateTime(process.create_time)),
    processFact('running', formatDuration(uptime)),
    processFact('virtual_memory', formatBytes(process.memory_vms)),
    processFact('memory_share', formatOptionalPercent(process.memory_percent)),
    processFact('cpu_time',
      t('user_kernel', {
        0: formatCpuTime(process.cpu_user), 1: formatCpuTime(process.cpu_system),
      })),
  );
  if (process.memory_peak !== null && process.memory_peak !== undefined) {
    facts.append(processFact('peak_memory', formatBytes(process.memory_peak)));
  }
  if (process.memory_private !== null && process.memory_private !== undefined) {
    facts.append(processFact('private_memory', formatBytes(process.memory_private)));
  }
  if (process.memory_shared !== null && process.memory_shared !== undefined) {
    facts.append(processFact('shared_memory', formatBytes(process.memory_shared)));
  }
  if (process.cpu_children_user !== null || process.cpu_children_system !== null) {
    facts.append(processFact('child_cpu',
      t('user_kernel', {
        0: formatCpuTime(process.cpu_children_user),
        1: formatCpuTime(process.cpu_children_system),
      })));
  }
  if (process.cpu_iowait !== null && process.cpu_iowait !== undefined) {
    facts.append(processFact('i_o_wait', formatCpuTime(process.cpu_iowait)));
  }
  if (process.nice !== null && process.nice !== undefined) {
    facts.append(processFact('priority', formatSignedCount(process.nice)));
  }
  if (process.io_priority) facts.append(processFact('i_o_priority', formatIoPriority(process.io_priority)));
  if (process.cpu_affinity) facts.append(processFact('cpu_affinity', formatAffinity(process.cpu_affinity)));
  if (process.ctx_switches) {
    facts.append(processFact('context_switches', formatContextSwitches(process.ctx_switches)));
  }
  if (process.io) facts.append(processFact('disk_i_o', formatIoCounters(process.io)));
  body.append(facts);
  if (process.exe) {
    const command = processCommand('executable', process.exe);
    command.dataset.processSection = 'exe';
    body.append(command);
  }
  if (process.cmdline) {
    const command = processCommand('command_line', process.cmdline);
    command.dataset.processSection = 'cmdline';
    body.append(command);
  }
  if (Array.isArray(process.threads)) {
    if (process.threads.length) {
      const threads = element('ul', null, {
        class: 'process-threads',
        role: 'group',
        'aria-label': t('threads_of_pid', { 0: formatCount(process.pid) }),
        'data-process-section': 'threads',
      });
      for (const thread of process.threads) threads.append(processThreadElement(thread));
      body.append(threads);
      if (process.threads_truncated) {
        body.append(element('p', 'extended_information_for_some_threads_was_not', {
          class: 'process-empty',
          'data-process-section': 'threads-truncated',
        }));
      }
    } else {
      body.append(element('p', 'no_threads_were_read', {
        class: 'process-empty',
        'data-process-section': 'threads-empty',
      }));
    }
  } else {
    body.append(element('p', 'thread_information_is_unavailable', {
      class: 'process-empty',
      'data-process-section': 'threads-unavailable',
    }));
  }
  const detail = element('div', null, {
    class: 'process-detail',
    'data-process-detail': processKey,
    'data-process-section': 'detail',
  });
  body.append(detail);
  renderProcessDetail(detail, process);
  if (Array.isArray(process.children) && process.children.length) {
    const children = element('ul', null, {
      class: 'process-children',
      role: 'group',
      'aria-label': t('child_processes_of_pid', { 0: formatCount(process.pid) }),
      'data-process-section': 'children',
    });
    for (const child of process.children) {
      children.append(processNodeElement(child, level + 1, rootPid, sampledAt));
    }
    body.append(children);
  }
  branch.append(row, body);
  node.append(branch);
  return node;
}
function formatProcessAddress(value) {
  if (!value || !value.ip) return '—';
  return `${value.ip}:${value.port === null || value.port === undefined ? '—' : value.port}`;
}
function processDetailList(process, groupKey, title, collection, itemText) {
  const processKey = processDetailKey(process);
  const groupStates = state.performanceProcessDetailGroups[processKey] || {};
  const group = element('details', null, {
    class: 'process-detail-group',
    'data-process-detail-group': groupKey,
  });
  group.open = Boolean(groupStates[groupKey]);
  group.addEventListener('toggle', () => {
    groupStates[groupKey] = group.open;
    state.performanceProcessDetailGroups[processKey] = groupStates;
  });
  group.append(element('summary', t('text_2', {
    0: t(title), 1: formatCount(collection ? collection.count : 0),
  })));
  if (!collection) {
    group.append(element('p', 'unavailable', { class: 'process-empty' }));
    return group;
  }
  if (!collection.items.length) {
    group.append(element('p', 'none', { class: 'process-empty' }));
    return group;
  }
  const list = element('ul', null, { class: 'process-detail-list' });
  for (const item of collection.items) list.append(rawElement('li', itemText(item)));
  if (collection.truncated) {
    list.append(element('li', t('showing_first_items', {
      0: formatCount(collection.items.length),
    }), {
      class: 'process-empty',
    }));
  }
  group.append(list);
  return group;
}
function renderProcessDetail(container, process) {
  const entry = state.performanceProcessDetails[processDetailKey(process)];
  if (!entry) {
    container.replaceChildren(button(
      'read_file_connection_and_memory_details',
      () => loadProcessDetail(process, container),
      'process-detail-button',
    ));
    return;
  }
  if (entry.loading) {
    container.replaceChildren(element('p', t('reading_process_details'), { class: 'process-empty' }));
    return;
  }
  if (entry.error) {
    container.replaceChildren(
      element('p', t('failed_to_read_process_details', { 0: entry.error }), { class: 'process-empty' }),
      button('retry', () => loadProcessDetail(process, container), 'process-detail-button'),
    );
    return;
  }
  const data = entry.data;
  if (!data || !data.available) {
    const message = data && data.reason === 'process_changed'
      ? t('the_process_restarted_or_the_pid_was_reused')
      : data && data.reason === 'process_not_found' ? t('the_process_has_exited') : t('process_details_are_unavailable');
    container.replaceChildren(element('p', message, { class: 'process-empty' }));
    return;
  }
  const summary = element('div', null, { class: 'process-detail-summary' });
  summary.append(
    element('span', t('open_files_2', { 0: formatCount(data.open_files ? data.open_files.count : 0) })),
    element('span', t('network_connections_2', { 0: formatCount(data.connections ? data.connections.count : 0) })),
    element('span', t('memory_maps_2', { 0: formatCount(data.memory_maps ? data.memory_maps.count : 0) })),
  );
  container.replaceChildren(summary);
  if (data.memory_full) {
    const facts = element('div', null, { class: 'process-facts process-detail-facts' });
    for (const [key, value] of Object.entries(data.memory_full)) {
      if (!processMemoryLabels[key] || (value === 0 && key !== 'rss' && key !== 'vms')) continue;
      facts.append(processFact(
        processMemoryLabels[key],
        processMemoryByteKeys.has(key) ? formatBytes(value) : formatCount(value),
      ));
    }
    if (facts.childElementCount) container.append(facts);
  }
  container.append(processDetailList(process, 'files', 'open_files', data.open_files, (item) => {
    const fd = item.fd === null || item.fd === undefined ? '' : ` · FD ${formatCount(item.fd)}`;
    const mode = item.mode ? ` · ${item.mode}` : '';
    return `${item.path || '—'}${fd}${mode}`;
  }));
  container.append(processDetailList(process, 'connections', 'network_connections', data.connections, (item) => {
    const status = item.status ? ` · ${item.status}` : '';
    return `${formatProcessAddress(item.laddr)} → ${formatProcessAddress(item.raddr)}${status}`;
  }));
  container.append(processDetailList(process, 'maps', 'memory_maps', data.memory_maps, (item) => {
    const metrics = item.metrics || {};
    const rss = metrics.rss === undefined ? '—' : formatBytes(metrics.rss);
    const size = metrics.size === undefined ? '—' : formatBytes(metrics.size);
    return t('rss_size', { 0: item.path || t('anonymous'), 1: rss, 2: size });
  }));
  if (Array.isArray(data.errors) && data.errors.length) {
    container.append(element('p', t('some_details_are_unavailable', {
      0: data.errors.join(t('text_5')),
    }), {
      class: 'process-empty',
    }));
  }
  container.append(button(
    'reload',
    () => loadProcessDetail(process, container),
    'process-detail-button',
  ));
}
async function loadProcessDetail(process, container) {
  const key = processDetailKey(process);
  state.performanceProcessDetails[key] = { loading: true };
  const initial = document.querySelector(`[data-process-detail="${key}"]`) || container;
  renderProcessDetail(initial, process);
  try {
    const query = new URLSearchParams({ create_time: String(process.create_time ?? '') });
    const data = await api(`/api/performance/processes/${process.pid}?${query.toString()}`);
    state.performanceProcessDetails[key] = { data };
  } catch (error) {
    if (error.authHandled || error.authObsolete) throw error;
    state.performanceProcessDetails[key] = { error: error.message || t('network_request_failed') };
  }
  const current = document.querySelector(`[data-process-detail="${key}"]`) || initial;
  renderProcessDetail(current, process);
}
function cleanupProcessDetails(data) {
  const valid = new Set();
  const walk = (nodes) => {
    for (const process of nodes || []) {
      valid.add(processDetailKey(process));
      walk(process.children);
    }
  };
  walk(data && data.roots);
  for (const key of Object.keys(state.performanceProcessDetails)) {
    if (!valid.has(key)) delete state.performanceProcessDetails[key];
  }
  for (const key of Object.keys(state.performanceProcessOpen)) {
    if (!valid.has(key)) delete state.performanceProcessOpen[key];
  }
  for (const key of Object.keys(state.performanceProcessDetailGroups)) {
    if (!valid.has(key)) delete state.performanceProcessDetailGroups[key];
  }
}
function processTreeNodeKey(node) {
  if (node.nodeType !== Node.ELEMENT_NODE) return null;
  if (node.dataset.processKey !== undefined) return node.dataset.processKey;
  if (node.dataset.threadKey !== undefined) return node.dataset.threadKey;
  if (node.dataset.processSection !== undefined) return node.dataset.processSection;
  if (node.dataset.processDetailGroup !== undefined) return node.dataset.processDetailGroup;
  return null;
}
function mergeProcessElement(existing, desired) {
  // details 的 open 是用户刚操作的实时状态；toggle 事件可能还在排队，不能按旧快照回写。
  const preserveOpen = existing.tagName === 'DETAILS';
  for (const attr of [...desired.attributes]) {
    if (preserveOpen && attr.name === 'open') continue;
    if (existing.getAttribute(attr.name) !== attr.value) existing.setAttribute(attr.name, attr.value);
  }
  for (const attr of [...existing.attributes]) {
    if (preserveOpen && attr.name === 'open') continue;
    if (!desired.hasAttribute(attr.name)) existing.removeAttribute(attr.name);
  }
}
function reconcileProcessNode(current, desired) {
  if (desired.nodeType === Node.TEXT_NODE) {
    if (current && current.nodeType === Node.TEXT_NODE) {
      if (current.nodeValue !== desired.nodeValue) current.nodeValue = desired.nodeValue;
      return current;
    }
    return desired;
  }
  if (desired.nodeType !== Node.ELEMENT_NODE) return desired;
  if (!current || current.nodeType !== Node.ELEMENT_NODE || current.tagName !== desired.tagName) {
    return desired;
  }
  mergeProcessElement(current, desired);
  reconcileProcessChildNodes(current, [...desired.childNodes]);
  return current;
}
function syncProcessChildNodes(parent, next) {
  const keep = new Set(next);
  for (const child of [...parent.childNodes]) {
    if (!keep.has(child)) child.remove();
  }
  let reference = parent.firstChild;
  for (const child of next) {
    if (child === reference) {
      reference = reference.nextSibling;
      continue;
    }
    parent.insertBefore(child, reference);
  }
}
function reconcileProcessChildNodes(parent, desired) {
  const current = [...parent.childNodes];
  // 详情容器同时包含有 key 的分组和无 key 的摘要、按钮；有 key 的子节点必须始终按 key 复用，
  // 否则内存信息增减会让分组的事件处理器绑定到其他分组的状态键。
  const keyed = new Map();
  const unkeyed = [];
  for (const node of current) {
    const key = processTreeNodeKey(node);
    if (key === null) unkeyed.push(node);
    else if (!keyed.has(key)) keyed.set(key, node);
  }
  let unkeyedIndex = 0;
  const next = desired.map((candidate) => {
    const key = processTreeNodeKey(candidate);
    if (key !== null) {
      const live = keyed.get(key);
      if (!live) return candidate;
      keyed.delete(key);
      return reconcileProcessNode(live, candidate);
    }
    const live = unkeyed[unkeyedIndex];
    unkeyedIndex += 1;
    return live ? reconcileProcessNode(live, candidate) : candidate;
  });
  syncProcessChildNodes(parent, next);
}
function reconcileProcessNodes(parent, desired) {
  reconcileProcessChildNodes(parent, desired);
}
function renderProcessTree(data) {
  const container = $('performance-process-tree');
  if (!container) return;
  const note = $('performance-processes-note');
  const readout = $('performance-processes-readout');
  if (!data) {
    if (note) {
      note.hidden = false;
      note.textContent = t('reading_olivos_process_tree');
    }
    if (readout) readout.textContent = '';
    container.replaceChildren();
    return;
  }
  if (!data.available || !Array.isArray(data.roots) || !data.roots.length) {
    if (note) {
      note.hidden = false;
      note.textContent = data.reason === 'statistics_unavailable'
        ? t('statistics_are_unavailable_cannot_read_the')
        : t('olivos_process_tree_is_unavailable');
    }
    if (readout) readout.textContent = '';
    container.replaceChildren();
    return;
  }
  if (note) {
    note.hidden = true;
    note.textContent = '';
  }
  if (readout) {
    readout.textContent = t('processes_threads', {
      0: formatCount(data.process_count),
      1: formatCount(data.thread_count),
      2: sampledAtText(data.sampled_at),
    });
  }
  let list = container.querySelector('.process-tree-list');
  if (!list) {
    list = element('ul', null, {
      class: 'process-tree-list',
      role: 'group',
      'aria-label': 'olivos_process_and_thread_tree',
    });
    container.replaceChildren(list);
  }
  reconcileProcessNodes(list, data.roots.map(
    (process) => processNodeElement(process, 1, data.root_pid, data.sampled_at)));
}
let processTreeRequestId = 0;
async function refreshPerformanceProcesses() {
  const requestId = ++processTreeRequestId;
  let data;
  try {
    data = await api('/api/performance/processes');
  } catch (error) {
    if (requestId === processTreeRequestId && !error.authHandled && !error.authObsolete) {
      state.performanceProcesses = {
        available: false,
        reason: 'statistics_unavailable',
        roots: [],
      };
      if (state.page === 'performance' && state.performanceCategory === 'processes') {
        renderProcessTree(state.performanceProcesses);
      }
    }
    throw error;
  }
  if (requestId !== processTreeRequestId) return;
  state.performanceProcesses = data;
  cleanupProcessDetails(data);
  if (state.page === 'performance' && state.performanceCategory === 'processes') {
    renderProcessTree(data);
  }
}
function renderPerformanceMini(container, values, { zeroPadding = false, capacity = 60 } = {}) {
  if (!container) return;
  const width = 100;
  const height = 22;
  const padding = 2;
  const windowCapacity = Math.max(2, Math.floor(Number(capacity)) || 60);
  const sampled = resampleTrendValues(values, windowCapacity, { zeroPadding });
  if (!sampled.hasData && !zeroPadding) {
    container.replaceChildren();
    return;
  }
  const numeric = sampled.values;
  const percentage = ['cpu', 'memory', 'disk'].includes(container.dataset.performanceMini);
  const maximum = percentage ? 100 : Math.max(1, ...numeric);
  const xFor = (index) => padding + (width - padding * 2) * (index / (windowCapacity - 1));
  const yFor = (value) => (
    height - padding - (height - padding * 2) * Math.min(1, value / maximum)
  );
  const points = numeric.map((value, index) => (
    `${xFor(index).toFixed(2)},${yFor(value).toFixed(2)}`
  ));
  const svg = svgNode('svg', {
    viewBox: `0 0 ${width} ${height}`,
    preserveAspectRatio: 'none',
    'aria-hidden': 'true',
  });
  svg.dataset.maximum = String(maximum);
  const baseline = height - padding;
  const area = svgNode('path', {
    class: 'mini-area',
    d: `M ${padding.toFixed(2)},${baseline.toFixed(2)} L ${points.join(' L ')} ` +
      `L ${xFor(numeric.length - 1).toFixed(2)},${baseline.toFixed(2)} Z`,
  });
  const line = svgNode('polyline', { class: 'mini-line', points: points.join(' ') });
  svg.append(area, line);
  container.replaceChildren(svg);
}
function showPerformanceStatisticsUnavailable(reason) {
  state.performanceStatistics = null;
  state.performanceStatisticsReason = reason || '';
  if (state.performanceNavOpen) setPerformanceNavOpen(false);
  const content = $('performance-content');
  const note = $('performance-statistics-note');
  const sampled = $('performance-sampled');
  if (content) content.hidden = true;
  if (note) {
    note.hidden = false;
    note.textContent = reason === 'statistics_warming_up'
      ? t('monitoring_is_starting_retrying_automatically')
      : t('performance_and_traffic_statistics_are');
  }
  if (sampled) sampled.textContent = '';
}
function renderPerformanceStatistics(data) {
  if (!data?.available || !data.performance || !data.traffic) {
    showPerformanceStatisticsUnavailable(data?.reason);
    return;
  }
  state.performanceStatistics = data;
  const content = $('performance-content');
  const note = $('performance-statistics-note');
  const sampled = $('performance-sampled');
  if (content) content.hidden = false;
  if (note) {
    note.hidden = true;
    note.textContent = '';
  }

  const performance = data.performance;
  const traffic = data.traffic;
  const system = performance.system || {};
  const cpu = performance.cpu || {};
  const memory = performance.memory || {};
  const disk = performance.disk || {};
  const network = performance.network || {};
  const process = performance.process || {};
  const selectedPerformanceWindow = performance.windows?.[state.performanceWindow] || null;
  const selectedTrafficWindow = traffic.windows?.[state.performanceWindow] || null;
  const history = selectedPerformanceWindow || performance.history || {};
  const timestamps = history.timestamps || [];
  const trafficHistory = selectedTrafficWindow
    ? trafficWindowHistory(selectedTrafficWindow)
    : (traffic.history || []);
  const trafficCapacity = selectedTrafficWindow?.capacity ?? traffic.history_capacity;
  const performanceMiniCapacity = Number(history.capacity) || 60;
  const trafficMiniCapacity = Number(trafficCapacity) || 60;
  const trafficInterval = Number(
    selectedTrafficWindow?.interval ?? traffic.bucket_seconds);
  const includeDate = performanceWindowUsesDate.has(state.performanceWindow);
  const trafficFormatValue = (value) => formatTrafficBucket(value, trafficInterval);
  syncPerformanceWindowControls(data);
  if (sampled) {
    sampled.textContent = sampledAtText(data.sampled_at);
  }
  const loadValue = formatLoad(cpu.load_1);
  const loadText = [cpu.load_1, cpu.load_5, cpu.load_15].map(formatLoad).join(' / ');
  const systemLoad = loadValue === '—' ? '' : t('load_2', { 0: loadValue });
  const processCpu = formatCpuCores(process.cpu_percent);
  const swap = memory.swap_percent === null || memory.swap_percent === undefined
    ? '—'
    : formatPercent(memory.swap_percent);
  const processSummary = t('processes_threads_2', {
    0: formatCount(process.count), 1: formatOptionalCount(process.threads),
  });
  const processScaleItems = [processSummary];
  if (process.handles !== null && process.handles !== undefined) {
    processScaleItems.push(t('handles_2', { 0: formatCount(process.handles) }));
  }
  if (process.num_fds !== null && process.num_fds !== undefined) {
    processScaleItems.push(t('file_descriptors', { 0: formatCount(process.num_fds) }));
  }
  const processScale = processScaleItems.join(' · ');
  const physicalCount = formatOptionalCount(cpu.physical_count);
  const frequency = formatFrequency(cpu.frequency_mhz);
  const failedRate = failureRatePercent(traffic);
  const overviewSummary = [
    [system.os, system.os_release].filter(Boolean).join(' '),
    system.architecture,
    [system.python_implementation, system.python_version].filter(Boolean).join(' '),
  ].filter(Boolean).join(' · ');

  setPerformanceReadout('performance-overview-readout', overviewSummary || '—');
  setPerformanceReadout('performance-cpu-readout',
    t('logical_cores_physical_cores', {
      0: formatPercent(cpu.percent), 1: formatCount(cpu.count), 2: physicalCount,
      3: frequency, 4: systemLoad,
    }));
  setPerformanceReadout('performance-memory-readout',
    `${formatPercent(memory.percent)} · ${formatBytes(memory.used)} / ${formatBytes(memory.total)} · Swap ${swap}`);
  setPerformanceReadout('performance-disk-usage-readout',
    t('volumes_3', {
      0: formatPercent(disk.percent), 1: formatBytes(disk.used),
      2: formatBytes(disk.total), 3: formatCount(disk.volume_count),
    }));
  setPerformanceReadout('performance-disk-io-readout',
    t('read_write_2', {
      0: formatRate(disk.read_bps), 1: formatOptionalPerSecond(disk.read_iops, 'times'),
      2: formatOptionalLatency(disk.read_latency_ms), 3: formatRate(disk.write_bps),
      4: formatOptionalPerSecond(disk.write_iops, 'times'),
      5: formatOptionalLatency(disk.write_latency_ms),
    }));
  setPerformanceReadout('performance-network-readout',
    t('down_up', {
      0: formatRate(network.recv_bps), 1: formatRate(network.sent_bps),
    }));
  setPerformanceReadout('performance-load-readout',
    t('olivos_load_2', { 0: processCpu, 1: processScale }));
  setPerformanceReadout('performance-process-count-readout', processSummary);
  setPerformanceReadout('performance-process-memory-readout',
    `${formatBytes(process.rss)} · ${processScale}`);
  setPerformanceReadout('performance-traffic-readout',
    t('inbound_min_outbound_min_failed_min', {
      0: formatCount(traffic.inbound_per_minute),
      1: formatCount(traffic.outbound_per_minute),
      2: formatCount(traffic.failed_per_minute),
    }));

  setPerformanceSummary('cpu', formatPercent(cpu.percent));
  setPerformanceSummary('overview', t('cores', {
    0: formatCount(cpu.count), 1: formatBytes(memory.total),
  }));
  setPerformanceSummary('memory', formatPercent(memory.percent));
  setPerformanceSummary('disk', formatPercent(disk.percent));
  setPerformanceSummary('network', `↓ ${formatRate(network.recv_bps)}`);
  setPerformanceReadout('performance-network-value',
    `↓ ${formatRate(network.recv_bps)} · ↑ ${formatRate(network.sent_bps)}`);
  setPerformanceSummary('traffic',
    `↓ ${formatCount(traffic.inbound_per_minute)} / ↑ ${formatCount(traffic.outbound_per_minute)}`);
  setPerformanceSummary('processes', processSummary);
  setPerformanceSummary('processes-detail', processScale);

  setPerformanceStat('cpu-model', formatOptionalText(system.cpu_model));
  setPerformanceStat('cpu-logical', formatCount(cpu.count));
  setPerformanceStat('system-cpu-model', formatOptionalText(system.cpu_model));
  setPerformanceStat('system-os', formatOptionalText(system.os));
  setPerformanceStat('system-os-release', formatOptionalText(system.os_release));
  setPerformanceStat('system-os-version', formatOptionalText(system.os_version));
  setPerformanceStat('system-architecture', formatOptionalText(system.architecture));
  setPerformanceStat('system-hostname', formatOptionalText(system.hostname));
  setPerformanceStat('system-python-version', formatOptionalText(system.python_version));
  setPerformanceStat('system-python-implementation', formatOptionalText(system.python_implementation));
  setPerformanceStat('system-cpu-logical', formatCount(cpu.count));
  setPerformanceStat('system-cpu-physical', physicalCount);
  setPerformanceStat('system-memory-total', formatBytes(memory.total));
  setPerformanceStat('system-working-directory', formatOptionalText(system.working_directory));
  setPerformanceStat('cpu-physical', physicalCount);
  setPerformanceStat('cpu-frequency', frequency);
  setPerformanceStat('cpu-machine-load', loadText);
  setPerformanceStat('cpu-load', processCpu);
  setPerformanceStat('cpu-processes', formatOptionalCount(process.count));
  setPerformanceStat('cpu-threads', formatOptionalCount(process.threads));
  const handlesFact = $('performance-fact-handles');
  if (handlesFact) {
    const handlesHidden = process.handles === null || process.handles === undefined;
    if (handlesFact.hidden !== handlesHidden) {
      handlesFact.hidden = handlesHidden;
      schedulePerformanceFactGridSync();
    }
  }
  setPerformanceStat('cpu-handles', formatOptionalCount(process.handles));
  setPerformanceStat('memory-used', formatBytes(memory.used));
  setPerformanceStat('memory-available', formatBytes(memory.available));
  setPerformanceStat('memory-total', formatBytes(memory.total));
  setPerformanceStat('memory-free', formatOptionalBytes(memory.free));
  setPerformanceStat('memory-cached', formatOptionalBytes(memory.cached));
  setPerformanceStat('memory-buffers', formatOptionalBytes(memory.buffers));
  setPerformanceStat('memory-shared', formatOptionalBytes(memory.shared));
  setPerformanceStat('memory-swap', swap);
  setPerformanceStat('memory-swap-total', formatOptionalBytes(memory.swap_total));
  setPerformanceStat('memory-swap-used', formatOptionalBytes(memory.swap_used));
  setPerformanceStat('memory-swap-free', formatOptionalBytes(memory.swap_free));
  setPerformanceStat('memory-swap-in', formatRate(memory.swap_in_bps));
  setPerformanceStat('memory-swap-out', formatRate(memory.swap_out_bps));
  setPerformanceStat('disk-percent', formatPercent(disk.percent));
  setPerformanceStat('disk-used', formatBytes(disk.used));
  setPerformanceStat('disk-total', formatBytes(disk.total));
  setPerformanceStat('disk-volumes', t('volumes_4', { 0: formatCount(disk.volume_count) }));
  setPerformanceStat('disk-read', formatRate(disk.read_bps));
  setPerformanceStat('disk-write', formatRate(disk.write_bps));
  setPerformanceStat('disk-read-iops', formatOptionalPerSecond(disk.read_iops, 'times'));
  setPerformanceStat('disk-write-iops', formatOptionalPerSecond(disk.write_iops, 'times'));
  setPerformanceStat('disk-read-latency', formatOptionalLatency(disk.read_latency_ms));
  setPerformanceStat('disk-write-latency', formatOptionalLatency(disk.write_latency_ms));
  setPerformanceStat('network-recv', formatRate(network.recv_bps));
  setPerformanceStat('network-sent', formatRate(network.sent_bps));
  setPerformanceStat('network-packets-recv',
    t('s_2', { 0: formatCount(network.packets_recv_per_second) }));
  setPerformanceStat('network-packets-sent',
    t('s_2', { 0: formatCount(network.packets_sent_per_second) }));
  setPerformanceStat('network-errors',
    t('in_out', {
      0: formatOptionalPerSecond(network.errin_per_second),
      1: formatOptionalPerSecond(network.errout_per_second),
    }));
  setPerformanceStat('network-drops',
    t('in_out', {
      0: formatOptionalPerSecond(network.dropin_per_second),
      1: formatOptionalPerSecond(network.dropout_per_second),
    }));
  setPerformanceStat('network-connections', formatOptionalCount(network.connection_count));
  setPerformanceStat('network-tcp-states', tcpStatesText(network.tcp_states));
  setPerformanceStat('traffic-in', t('min_2', { 0: formatCount(traffic.inbound_per_minute) }));
  setPerformanceStat('traffic-out', t('min_2', { 0: formatCount(traffic.outbound_per_minute) }));
  setPerformanceStat('traffic-in-total', formatCount(traffic.inbound_total));
  setPerformanceStat('traffic-out-total', formatCount(traffic.outbound_total));
  setPerformanceStat('traffic-events', t('min_2', { 0: formatCount(traffic.event_per_minute) }));
  setPerformanceStat('traffic-failed', t('min_2', { 0: formatCount(traffic.failed_per_minute) }));
  setPerformanceStat('traffic-failed-rate', formatPercent(failedRate));
  setPerformanceStat('traffic-failed-total', formatCount(traffic.failed_total));

  renderPerformanceCores(cpu.per_cpu_percent);
  renderPerformanceVolumes(disk.volumes);
  renderPerformanceInterfaces(network.interfaces);

  renderPerformanceMini(
    document.querySelector('[data-performance-mini="cpu"]'), history.cpu_percent || [],
    {capacity: performanceMiniCapacity});
  renderPerformanceMini(
    document.querySelector('[data-performance-mini="memory"]'), history.memory_percent || [],
    {capacity: performanceMiniCapacity});
  renderPerformanceMini(
    document.querySelector('[data-performance-mini="disk"]'), history.disk_percent || [],
    {capacity: performanceMiniCapacity});
  renderPerformanceMini(
    document.querySelector('[data-performance-mini="network"]'), history.network_recv_bps || [],
    {capacity: performanceMiniCapacity});
  renderPerformanceMini(
    document.querySelector('[data-performance-mini="traffic"]'),
    trafficBucketValues(traffic, 'inbound', trafficHistory),
    {zeroPadding: true, capacity: trafficMiniCapacity});
  renderPerformanceMini(
    document.querySelector('[data-performance-mini="processes"]'), history.process_threads || [],
    {capacity: performanceMiniCapacity});

  renderTrend($('performance-cpu-chart'), [
    {
      className: 'chart-series-cpu', legendClass: 'legend-cpu', label: 'cpu_usage',
      formatValue: formatPercent, values: history.cpu_percent || [], percentage: true,
    },
    {
      className: 'chart-series-machine-load', legendClass: 'legend-machine-load', label: 'load',
      formatValue: formatLoad, values: history.load_1 || [],
    },
  ], null, history.capacity, { timestamps, includeDate });
  renderTrend($('performance-memory-chart'), [
    {
      className: 'chart-series-memory', legendClass: 'legend-memory', label: 'memory_usage',
      formatValue: formatPercent, values: history.memory_percent || [], percentage: true,
    },
    {
      className: 'chart-series-swap', legendClass: 'legend-swap', label: 'swap_usage',
      formatValue: formatPercent, values: history.swap_percent || [], percentage: true,
    },
    {
      className: 'chart-series-swap-in', legendClass: 'legend-swap-in', label: 'swap_in',
      formatValue: formatRate, values: history.swap_in_bps || [],
    },
    {
      className: 'chart-series-swap-out', legendClass: 'legend-swap-out', label: 'swap_out',
      formatValue: formatRate, values: history.swap_out_bps || [],
    },
  ], null, history.capacity, { timestamps, includeDate, scale: 'log' });
  renderTrend($('performance-disk-usage-chart'), [
    {
      className: 'chart-series-disk', legendClass: 'legend-disk', label: 'disk_usage',
      formatValue: formatPercent, values: history.disk_percent || [], percentage: true,
    },
  ], 100, history.capacity, { timestamps, includeDate });
  renderTrend($('performance-disk-io-chart'), [
    {
      className: 'chart-series-disk-read', legendClass: 'legend-disk-read', label: 'read',
      formatValue: formatRate, values: history.disk_read_bps || [],
    },
    {
      className: 'chart-series-disk-write', legendClass: 'legend-disk-write', label: 'write',
      formatValue: formatRate, values: history.disk_write_bps || [],
    },
  ], null, history.capacity, { timestamps, includeDate, scale: 'log' });
  renderTrend($('performance-network-chart'), [
    {
      className: 'chart-series-network-down', legendClass: 'legend-network-down', label: 'network_downlink',
      formatValue: formatRate, values: history.network_recv_bps || [],
    },
    {
      className: 'chart-series-network-up', legendClass: 'legend-network-up', label: 'network_uplink',
      formatValue: formatRate, values: history.network_sent_bps || [],
    },
  ], null, history.capacity, { timestamps, includeDate, scale: 'log' });
  renderTrend($('performance-load-chart'), [
    {
      className: 'chart-series-load', legendClass: 'legend-load', label: 'olivos_load',
      formatValue: formatCpuCores, values: history.process_cpu_percent || [],
    },
  ], null, history.capacity, { timestamps, includeDate });
  renderTrend($('performance-process-count-chart'), [
    {
      className: 'chart-series-process-count', legendClass: 'legend-process-count', label: 'process_count',
      formatValue: formatCount, values: history.process_count || [],
    },
    {
      className: 'chart-series-process-thread-count', legendClass: 'legend-process-thread-count',
      label: 'thread_count', formatValue: formatCount, values: history.process_threads || [],
    },
  ], null, history.capacity, { timestamps, includeDate });
  renderTrend($('performance-process-memory-chart'), [
    {
      className: 'chart-series-process-memory', legendClass: 'legend-process-memory',
      label: 'olivos_process_memory', formatValue: formatBytes, values: history.process_rss || [],
    },
  ], null, history.capacity, { timestamps, includeDate });
  renderTrend($('performance-traffic-chart'), [
    {
      className: 'chart-series-inbound', legendClass: 'legend-inbound', label: 'inbound',
      formatValue: trafficFormatValue, zeroPadding: true,
      values: trafficBucketValues(traffic, 'inbound', trafficHistory),
    },
    {
      className: 'chart-series-outbound', legendClass: 'legend-outbound', label: 'outbound',
      formatValue: trafficFormatValue, zeroPadding: true,
      values: trafficBucketValues(traffic, 'outbound', trafficHistory),
    },
  ], null, trafficCapacity, {
    timestamps: trafficHistory.map((item) => item.ts),
    includeDate,
  });
  renderTrend($('performance-failure-chart'), [
    {
      className: 'chart-series-failed', legendClass: 'legend-failed', label: 'failures',
      formatValue: trafficFormatValue, zeroPadding: true,
      values: trafficBucketValues(traffic, 'failed', trafficHistory),
    },
  ], null, trafficCapacity, {
    timestamps: trafficHistory.map((item) => item.ts),
    includeDate,
  });
  setPerformanceCategory(state.performanceCategory);
}
function uptimeText(milliseconds) {
  const total = Math.max(0, Math.floor(milliseconds / 1000));
  const days = Math.floor(total / 86400);
  const hours = Math.floor(total / 3600) % 24;
  const minutes = Math.floor(total / 60) % 60;
  const seconds = total % 60;
  const pad = (value) => String(value).padStart(2, '0');
  return t('uptime_d_h_min_s', {
    0: days, 1: pad(hours), 2: pad(minutes), 3: pad(seconds),
  });
}
// 服务端 uptime 只有整数秒，把它视为区间下界；本地用 performance.now() 推进，
// 新心跳只收紧区间，超出区间时以有界速率追赶，避免回退、跳秒和抖动。
function applyUptimeStatus(status, startedAt, receivedAt) {
  const seconds = Math.max(0, Math.floor(Number(status.uptime) || 0));
  const rtt = Math.max(0, receivedAt - startedAt);
  const lower = seconds * 1000 + rtt / 2;
  const upper = (seconds + 1) * 1000 + rtt / 2;
  const previous = state.uptimeSnapshot;
  const reset = state.uptimeClock === null || (
    previous && (
      seconds + 3 < previous.seconds
      || state.uptimeClock.valueMs > upper + 2000
    )
  );
  state.uptimeSnapshot = { seconds, receivedAt, rtt, lower, upper };
  if (reset) {
    state.uptimeClock = {
      valueMs: lower + 500,
      updatedAt: receivedAt,
      sampleAt: receivedAt,
      lower,
      upper,
    };
  } else {
    state.uptimeClock.sampleAt = receivedAt;
    state.uptimeClock.lower = lower;
    state.uptimeClock.upper = upper;
  }
}
function updateUptime(now = performance.now()) {
  if (state.page !== 'dashboard' || !state.uptimeClock) return;
  const clock = state.uptimeClock;
  const delta = Math.max(0, now - clock.updatedAt);
  clock.updatedAt = now;
  const elapsed = Math.max(0, now - clock.sampleAt);
  const lower = clock.lower + elapsed;
  const upper = clock.upper + elapsed;
  const rate = clock.valueMs < lower ? 1.08 : clock.valueMs > upper ? 0.92 : 1;
  clock.valueMs += delta * rate;
  const seconds = Math.floor(clock.valueMs / 1000);
  const language = locale();
  if (clock.displayedSecond !== seconds || clock.language !== language) {
    clock.displayedSecond = seconds;
    clock.language = language;
    $('runtime').textContent = uptimeText(clock.valueMs);
  }
}
function startUptimeLoop() {
  if (state.uptimeTimer !== null || document.hidden) return;
  const step = () => {
    state.uptimeTimer = null;
    if (!state.token || state.page !== 'dashboard' || document.hidden) return;
    updateUptime();
    // 只显示整数秒。按校时最快速率提前唤醒，而非每次屏幕刷新都重做本地化。
    const remaining = 1000 - ((state.uptimeClock?.valueMs || 0) % 1000);
    state.uptimeTimer = window.setTimeout(step, Math.max(16, remaining / 1.08));
  };
  step();
}
function stopUptimeLoop() {
  if (state.uptimeTimer === null) return;
  window.clearTimeout(state.uptimeTimer);
  state.uptimeTimer = null;
}
let statusRequestId = 0;
let accountNicknameVersion = 0;
async function refreshStatus() {
  const requestId = ++statusRequestId;
  const nicknameVersion = accountNicknameVersion;
  const startedAt = performance.now();
  const status = await api(state.page === 'performance'
    ? '/api/status?windows=1'
    : '/api/status');
  const receivedAt = performance.now();
  // 请求可能重叠：先发的后到会覆盖更新的状态，晚到的旧响应直接丢弃。
  if (requestId !== statusRequestId) return;
  state.instance = status.instance || null;
  restoreUpdate(state.instance?.update);
  syncRestartButton();
  if (state.instance?.operation) {
    handleUpdateLifecycle(state.instance.operation);
    handleRestartLifecycle(state.instance.operation);
  }
  if (!state.token) return;
  if (Number.isInteger(status.plugin_page_cache)) {
    state.frameCacheLimit = Math.max(1, status.plugin_page_cache);
    trimFrames();
  }
  const values = [locale(), status.version, status.current_tag, status.svn, status.version_slogan,
    status.accounts, status.enabled, status.online];
  if (!lastStatusCards || values.some((value, i) => value !== lastStatusCards[i])) {
    const cards = $('status-cards');
    const nodes = [versionCard(status)];
    for (const [label, value] of [
      ['accounts', status.accounts],
      ['enabled_3', status.enabled],
      ['online', status.online],
    ]) {
      const card = element('div', null, { class: 'panel card' });
      card.append(element('span', label), rawElement('strong', value));
      nodes.push(card);
    }
    cards.replaceChildren(...nodes);
    if (!lastStatusCards) restartMotionClass(cards, 'is-entering', 220);
    lastStatusCards = values;
  }
  applyUptimeStatus(status, startedAt, receivedAt);
  updateUptime(receivedAt);
  $('online-note').textContent = status.unknown
    ? t('enabled_accounts_have_no_connection_status', { 0: status.unknown })
    : '';
  $('unknown-status').hidden = !status.unknown;
  $('unknown-accounts').replaceChildren();
  for (const account of status.unknown_accounts) {
    const item = element('li');
    item.append(
      rawElement('strong', account.id),
      rawElement('span', `${account.platform_type} / ${account.sdk_type} / ${account.model_type}`),
    );
    $('unknown-accounts').append(item);
  }
  state.updateAvailable = status.update_available;
  renderUpdateStatus();
  if (state.page === 'performance') {
    renderPerformanceStatistics(status.statistics);
    if (state.performanceCategory === 'processes') {
      refreshPerformanceProcesses().catch(notifyError);
    }
  } else if (state.page === 'dashboard') {
    renderStatistics(status.statistics);
  }
  const connections = status.account_connections || {};
  const needsNicknames = state.page === 'accounts' && Object.entries(connections).some(([hash, connection]) =>
    connection === 'online' && state.accountConnections[hash] !== 'online');
  state.accountConnections = connections;
  if (nicknameVersion === accountNicknameVersion) state.accountNicknames = status.account_nicknames || {};
  if (state.page === 'accounts') renderAccounts();
  if (needsNicknames) loadAccountNicknames().catch(notifyError);
}

const accountRowIds = new WeakMap();
const replacedAccounts = new WeakSet();
let lastAccountRowId = 0;
let accountDeleteRequest = null;
let viewAccountRequest = 0;
let loadAccountsRequest = 0;

function accountRowId(account) {
  if (!accountRowIds.has(account)) accountRowIds.set(account, ++lastAccountRowId);
  return accountRowIds.get(account);
}

function replaceAccount(index, account) {
  const old = state.accounts[index];
  accountRowIds.set(account, accountRowId(old));
  if (replacedAccounts.has(old)) replacedAccounts.add(account);
  state.accounts[index] = account;
}

function accountCategory(account) {
  return presetLabel(presetFor(account)) ||
    `${account.platform_type} / ${account.sdk_type} / ${account.model_type}`;
}

function accountNickname(account, saved) {
  // 编辑中的 hash 引用原配置，不能用来显示其他身份或替换记录的昵称。
  if (!saved || replacedAccounts.has(account) || String(saved.id) !== String(account.id) ||
      saved.sdk_type !== account.sdk_type || saved.platform_type !== account.platform_type ||
      saved.model_type !== account.model_type) return '';
  return state.accountNicknames[account.hash] || '';
}

function accountListEntries() {
  const terms = state.accountSearch.toLowerCase().split(/\s+/).filter(Boolean);
  const saved = new Map(state.savedAccounts.map((account) => [account.hash, account]));
  const entries = [];
  state.accounts.forEach((account, index) => {
    const category = accountCategory(account);
    if (state.accountCategory && category !== state.accountCategory) return;
    const nickname = accountNickname(account, saved.get(account.hash));
    if (terms.length) {
      const keys = [account.id, nickname, category, account.sdk_type, account.platform_type, account.model_type]
        .join(' ').toLowerCase();
      if (!terms.every((term) => keys.includes(term))) return;
    }
    entries.push({ account, index, category, nickname });
  });
  return entries;
}

function updateAccountCategories() {
  const select = $('account-category');
  const categories = [...new Set(state.accounts.map(accountCategory))].sort((a, b) => a.localeCompare(b, locale()));
  // 保留当前分类，即使删除了这类账号的最后一条，直到用户主动清除筛选。
  if (state.accountCategory && !categories.includes(state.accountCategory)) categories.push(state.accountCategory);
  if (categories.length + 1 === select.options.length &&
      categories.every((value, index) => value === select.options[index + 1].value)) return;
  if (selectMenuState.select === select) closeSelectMenu(true);
  select.replaceChildren(new Option(t('all_categories'), ''), ...categories.map((value) => new Option(value, value)));
  select.value = state.accountCategory;
}

function toggleAccountSearch(open) {
  const search = $('account-search');
  $('account-search-toggle').setAttribute('aria-expanded', String(open));
  if (open) {
    showWithMotion(search, { durationMs: 200 });
    search.focus({ preventScroll: true });
    loadAccountNicknames().catch(notifyError);
  } else {
    search.value = state.accountSearch = '';
    hideWithMotion(search, { durationMs: 140 });
  }
}

function loadAccountNicknames() {
  return api('/api/accounts/nicknames', { method: 'POST' });
}

function formatAccountEndpoint(server) {
  const rawHost = String(server?.host ?? '').trim();
  const host = rawHost.toUpperCase() === 'NONEED' ? '' : rawHost;
  const port = String(server?.port ?? '').trim();
  if (host && port) return `${host}:${port}`;
  if (host) return host;
  return !rawHost && port ? `:${port}` : '';
}

function accountListFiltering() {
  return Boolean(state.accountSearch || state.accountCategory);
}

function accountScrollContainer() {
  return $('page-scroll');
}

function openAccountDeletion(account) {
  const dialog = $('account-delete-dialog');
  if (dialog.open && !dialog.classList.contains('is-closing')) return;
  const scroll = accountScrollContainer();
  accountDeleteRequest = { account, scroll, top: scroll.scrollTop, left: scroll.scrollLeft };
  $('account-delete-message').textContent = t('delete_account_this_takes_effect_after_save_and', { 0: account.id });
  openDialogSmooth(dialog);
  // 不依赖手机系统确认框恢复页面视口，也不让弹窗聚焦移动下面的列表。
  scroll.scrollTop = accountDeleteRequest.top;
  scroll.scrollLeft = accountDeleteRequest.left;
}

function finishAccountDeletion(confirmed = false, { immediate = false } = {}) {
  if (!accountDeleteRequest) return;
  const { account, scroll, top, left } = accountDeleteRequest;
  accountDeleteRequest = null;
  closeDialogSmooth($('account-delete-dialog'), { immediate });
  if (confirmed) {
    // 确认期间可能有异步重绘；按原账号对象定位，不沿用旧的列表索引。
    const index = state.accounts.indexOf(account);
    if (index !== -1) {
      state.accounts.splice(index, 1);
      state.selectedAccounts.delete(accountRowId(account));
      dirty();
      renderAccounts();
    }
  }
  scroll.scrollTop = top;
  scroll.scrollLeft = left;
  updateBackToTop();
  flushAccountsReload();
}

function canonicalAccountValue(value) {
  if (Array.isArray(value)) return value.map(canonicalAccountValue);
  if (!value || typeof value !== 'object') return value;
  const result = {};
  for (const key of Object.keys(value).sort()) {
    if (key === '_source_index') continue;
    result[key] = canonicalAccountValue(value[key]);
  }
  return result;
}

function isAccountDirty(account, index) {
  if (!state.dirty) return false;
  const saved = state.savedAccounts[index];
  if (!saved) return true;
  return JSON.stringify(canonicalAccountValue(account)) !==
    JSON.stringify(canonicalAccountValue(saved));
}

function syncAccountsDirtyBar() {
  const bar = $('accounts-dirty-bar');
  if (!bar) return;
  const visible = state.dirty && state.page === 'accounts';
  if (visible) showWithMotion(bar, { durationMs: 200 });
  else hideWithMotion(bar, { durationMs: 140 });
  const text = $('accounts-dirty-bar-text');
  if (text) text.textContent = t('unsaved_changes');
}

function setAccountSelection(rowId, selected, card = null) {
  if (selected) state.selectedAccounts.add(rowId);
  else state.selectedAccounts.delete(rowId);
  const target = card || $('account-rows')?.querySelector(`.account-card[data-account-row-id="${rowId}"]`);
  target?.classList.toggle('is-selected', selected);
  const checkbox = target?.querySelector('.account-select');
  if (checkbox) checkbox.checked = selected;
}

function updateAccountSelection(entries) {
  const count = state.selectedAccounts.size;
  const all = $('accounts-select-all');
  if (all) {
    all.disabled = entries.length === 0;
    all.checked = count > 0 && count === entries.length;
    all.indeterminate = count > 0 && !all.checked;
  }
  const copy = $('export-accounts-copy');
  copy.textContent = count
    ? t('copy_selected_2', { 0: count })
    : t('copy_selected');
  copy.disabled = $('export-accounts-menu-toggle').disabled = count === 0;
  if (!count && activeSplitMenu?.id === 'account-export-split') closeSplitMenu();
}

function selectedAccounts() {
  return state.accounts.filter((row) => state.selectedAccounts.has(accountRowId(row)));
}

function dirty() {
  state.dirty = true;
  state.accountEditGeneration += 1;
  finishAccountDrag(false, false);
  $('accounts-dirty').textContent = t('unsaved_changes');
  syncAccountsDirtyBar();
}
function setAccountOperation(busy) {
  state.accountOperation = busy;
  for (const id of ['save-accounts', 'accounts-apply-bar', 'accounts-discard', 'refresh-accounts']) {
    $(id).disabled = busy;
  }
}

function accountReloadBlocked() {
  return state.dirty || state.accountOperation || state.accountDragging || pendingAccountDrag ||
    accountDeleteRequest || $('account-dialog').open || $('account-info-dialog').open;
}

function flushAccountsReload() {
  if (state.pendingAccountsReload && !accountReloadBlocked()) loadAccounts().catch(notifyError);
}

async function loadAccounts({ discard = false } = {}) {
  if (!discard && accountReloadBlocked()) {
    state.pendingAccountsReload = true;
    return false;
  }
  state.pendingAccountsReload = false;
  const request = ++loadAccountsRequest;
  const generation = state.accountEditGeneration;
  let result;
  try {
    result = await api('/api/accounts');
  } catch (error) {
    if (request === loadAccountsRequest) throw error;
    return false;
  }
  if (request !== loadAccountsRequest || generation !== state.accountEditGeneration) return false;
  if (!discard && accountReloadBlocked()) {
    state.pendingAccountsReload = true;
    return false;
  }
  if (discard && $('account-dialog').open) return false;
  if (!discard && result.revision === state.revision) return true;
  finishAccountDeletion();
  state.accounts = result.account;
  state.selectedAccounts.clear();
  state.savedAccounts = clone(result.account);
  state.revision = result.revision;
  state.dirty = false;
  state.accountEditGeneration += 1;
  $('accounts-dirty').textContent = '';
  renderAccounts();
  return true;
}

async function discardAccountChanges() {
  if (state.accountOperation) return;
  const auth = state.authGeneration;
  setAccountOperation(true);
  finishAccountDrag(false, false);
  try {
    if (await loadAccounts({ discard: true })) {
      await refreshStatus();
      await loadAccountNicknames();
    }
  } finally {
    if (auth === state.authGeneration) {
      setAccountOperation(false);
      flushAccountsReload();
    }
  }
}
function cardRegion(label, valueNode, valueClass = '') {
  const region = element('div', null, { class: 'card-region' });
  region.append(element('span', label, { class: 'region-label' }));
  const value = element('div', null, {
    class: valueClass ? `region-value ${valueClass}` : 'region-value',
  });
  if (typeof valueNode === 'string') value.textContent = valueNode;
  else if (Array.isArray(valueNode)) value.append(...valueNode);
  else value.append(valueNode);
  region.append(value);
  return region;
}

function renderAccounts() {
  if (state.accountDragging || pendingAccountDrag) {
    state.pendingAccountsRedraw = true;
    return;
  }
  state.pendingAccountsRedraw = false;
  const rows = $('account-rows');
  const scroll = accountScrollContainer();
  const top = scroll.scrollTop;
  const left = scroll.scrollLeft;
  updateAccountCategories();
  const entries = accountListEntries();
  const filtering = accountListFiltering();
  $('account-filter-note').hidden = !filtering;
  syncAccountsDirtyBar();
  if (state.selectedAccounts.size) {
    const visibleIds = new Set(entries.map(({ account }) => accountRowId(account)));
    for (const id of state.selectedAccounts) {
      if (!visibleIds.has(id)) state.selectedAccounts.delete(id);
    }
  }
  const active = document.activeElement;
  const focusClass = ['account-drag-handle', 'account-select', 'switch']
    .find((name) => active?.classList.contains(name));
  const focusRow = focusClass ? active.closest('.account-card')?.dataset.accountRowId : null;
  const savedByHash = new Map(state.savedAccounts.map((row) => [row.hash, row]));
  rows.replaceChildren();
  if (!entries.length) {
    rows.append(element('div', filtering ? 'no_matching_accounts' : 'no_accounts_yet_add_one', {
      class: 'account-empty',
    }));
  }
  for (const { account, index, category, nickname } of entries) {
    const rowId = accountRowId(account);
    const savedRow = account.hash ? savedByHash.get(account.hash) : null;
    const sameIdentity = Boolean(
      savedRow &&
      !replacedAccounts.has(account) &&
      ['id', 'sdk_type', 'platform_type'].every(
        (key) => String(savedRow[key] ?? '') === String(account[key] ?? ''),
      ),
    );
    let statusKey;
    let statusText;
    if (!account.enable) {
      statusKey = 'disabled';
      statusText = t('disabled');
    } else if (!sameIdentity) {
      statusKey = 'pending';
      statusText = t('pending_apply');
    } else {
      const connection = state.accountConnections[account.hash];
      if (connection === 'online') {
        statusKey = 'online';
        statusText = t('online');
      } else if (connection === 'offline') {
        statusKey = 'offline';
        statusText = t('offline');
      } else {
        statusKey = 'unknown';
        statusText = t('unknown_status');
      }
    }
    const isDirty = isAccountDirty(account, index);
    const cardClasses = ['account-card'];
    if (statusKey === 'disabled') cardClasses.push('is-disabled');
    else if (statusKey === 'offline') cardClasses.push('is-offline');
    if (isDirty) cardClasses.push('is-dirty');
    if (state.selectedAccounts.has(rowId)) cardClasses.push('is-selected');
    const card = element('article', null, {
      class: cardClasses.join(' '),
      role: 'listitem',
    });
    card.dataset.accountRowId = String(rowId);
    card.dataset.accountStatus = statusKey;
    card.dataset.connection = statusKey;
    card.dataset.dirty = isDirty ? 'true' : 'false';

    const head = element('div', null, { class: 'account-card-head' });
    const controls = element('div', null, { class: 'account-row-controls' });
    const handle = element('button', '⠿', {
      type: 'button', class: 'account-drag-handle', 'aria-label': t('reorder_account', { 0: account.id }),
      title: t(filtering ? 'order_cannot_be_changed_while_filtering' : 'drag_to_reorder_or_press_the_arrow_keys_to_move'),
    });
    handle.disabled = filtering;
    handle.onpointerdown = (event) => startAccountDrag(event, index);
    handle.onlostpointercapture = (event) => endAccountDrag(event, false);
    handle.onkeydown = (event) => {
      const direction = { ArrowUp: -1, ArrowDown: 1 }[event.key];
      if (!direction || state.accountOperation || state.accountDragging || pendingAccountDrag) return;
      event.preventDefault();
      const beforeRects = captureAccountCardRects();
      if (reorderAccounts(index, index + direction)) {
        renderAccounts();
        document.activeElement.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        animateAccountCards(beforeRects, String(rowId));
      }
    };
    const select = element('input', null, {
      type: 'checkbox', class: 'account-select', 'aria-label': t('select_account', { 0: account.id }),
    });
    select.checked = state.selectedAccounts.has(rowId);
    select.onchange = () => {
      setAccountSelection(rowId, select.checked, card);
      updateAccountSelection(entries);
    };
    controls.append(handle, select);

    const preset = presetFor(account);
    const typeLabel = presetLabel(preset) || state.schema?.custom_label || t('custom');
    const identity = element('div', null, { class: 'account-card-identity' });
    const titleRow = element('div', null, { class: 'account-card-title-row' });
    if (nickname) {
      titleRow.append(rawElement('span', nickname, { class: 'account-nickname' }));
    } else {
      titleRow.append(rawElement('span', String(account.id), { class: 'account-card-name' }));
    }
    const statusBadge = element('span', null, {
      class: `account-status-badge is-${statusKey}`,
      'data-status': statusKey,
    });
    statusBadge.append(
      element('span', null, { class: 'status-dot', 'aria-hidden': 'true' }),
      rawElement('span', statusText),
    );
    titleRow.append(statusBadge);
    if (isDirty) {
      titleRow.append(element('span', 'unsaved', { class: 'account-draft-badge' }));
    }
    const subtitle = rawElement(
      'div',
      nickname ? String(account.id) : (presetLabel(preset) || category),
      { class: 'account-card-id' },
    );
    identity.append(titleRow, subtitle);

    const enabled = element('input', null, {
      type: 'checkbox',
      class: 'switch',
      role: 'switch',
      'aria-label': t('enable_account', { 0: account.id }),
    });
    enabled.checked = Boolean(account.enable);
    enabled.onchange = () => {
      account.enable = enabled.checked;
      dirty();
      renderAccounts();
    };
    head.append(controls, identity, enabled);

    const regions = element('div', null, { class: 'card-regions' });
    const typeNodes = [rawElement('span', typeLabel)];
    if (account.debug) typeNodes.push(element('span', 'debug', { class: 'account-inline-tag' }));
    const endpoint = formatAccountEndpoint(account.server);
    const connNodes = [rawElement('span', account.server?.type || '—')];
    if (account.server?.auto) connNodes.push(element('span', 'auto_config', { class: 'account-inline-tag' }));
    if (endpoint) connNodes.push(rawElement('span', endpoint, { class: 'region-sub mono' }));
    regions.append(
      cardRegion('account_type', typeNodes),
      cardRegion('platform', account.platform_type || '—'),
      cardRegion('sdk_protocol', `${account.sdk_type} / ${account.model_type}`, 'mono'),
      cardRegion('connection_configuration', connNodes),
    );

    const actions = element('div', null, { class: 'actions account-card-actions' });
    actions.append(
      button('view', () => viewAccount(index)),
      button('edit', () => editAccount(index)),
      button('copy', () => copyAccounts([account])),
      button('delete_2', () => openAccountDeletion(account), 'danger'),
    );
    card.append(head, regions, actions);
    card.ondblclick = (ev) => {
      if (!ev.target.closest('button, input, a, label')) editAccount(index);
    };
    rows.append(card);
    if (String(rowId) === focusRow) card.querySelector(`.${focusClass}`)?.focus({ preventScroll: true });
  }
  rows.append(accountDropSlot);
  updateAccountSelection(entries);
  scroll.scrollTop = top;
  scroll.scrollLeft = left;
  updateBackToTop();
}

function reorderAccounts(from, to) {
  if (accountListFiltering() || from === to || to < 0 || to >= state.accounts.length) return false;
  const [account] = state.accounts.splice(from, 1);
  state.accounts.splice(to, 0, account);
  dirty();
  return true;
}

const accountDropSlot = element('div', null, { class: 'account-drop-slot', hidden: '', 'aria-hidden': 'true' });
let pendingAccountDrag = null;

function captureAccountCardRects() {
  const rects = new Map();
  const container = $('account-rows');
  if (!container) return rects;
  for (const card of container.querySelectorAll('.account-card')) {
    if (card.dataset.accountRowId) {
      const rect = card.getBoundingClientRect();
      rects.set(card.dataset.accountRowId, { left: rect.left, top: rect.top });
    }
  }
  return rects;
}

function animateAccountCards(beforeRects, elevatedRowId = null) {
  if (!beforeRects?.size || reducedMotionQuery.matches) return;
  const container = $('account-rows');
  if (!container) return;
  for (const card of container.querySelectorAll('.account-card')) {
    const rowId = card.dataset.accountRowId;
    const before = beforeRects.get(rowId);
    if (!before || typeof card.animate !== 'function') continue;
    const after = card.getBoundingClientRect();
    const dx = before.left - after.left;
    const dy = before.top - after.top;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) continue;
    const elevated = elevatedRowId !== null && rowId === String(elevatedRowId);
    const xStr = Math.abs(dx) < 0.01 ? '0' : `${dx}px`;
    const yStr = Math.abs(dy) < 0.01 ? '0' : `${dy}px`;
    const animation = card.animate(
      [
        { transform: `translate3d(${xStr}, ${yStr}, 0)` },
        { transform: 'translate3d(0, 0, 0)' },
      ],
      { duration: 220, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' },
    );
    if (elevated) {
      card.classList.add('account-row-settling');
      animation.onfinish = animation.oncancel = () => card.classList.remove('account-row-settling');
    }
  }
}

function attachAccountDragListeners(drag) {
  drag.onMove = (event) => moveAccountDrag(event);
  drag.onUp = (event) => endAccountDrag(event, true);
  drag.onCancel = (event) => endAccountDrag(event, false);
  document.addEventListener('pointermove', drag.onMove);
  document.addEventListener('pointerup', drag.onUp);
  document.addEventListener('pointercancel', drag.onCancel);
}

function removeAccountDragListeners(drag) {
  if (!drag) return;
  if (drag.onMove) document.removeEventListener('pointermove', drag.onMove);
  if (drag.onUp) document.removeEventListener('pointerup', drag.onUp);
  if (drag.onCancel) document.removeEventListener('pointercancel', drag.onCancel);
}

function startAccountDrag(event, from) {
  if (accountListFiltering() || !event.isPrimary || event.button !== 0 || state.accountOperation ||
      state.accountDragging || pendingAccountDrag || state.accounts.length < 2) return;
  const handle = event.currentTarget;
  const container = $('account-rows');
  const cards = [...container.querySelectorAll('.account-card')];
  if (!cards[from]) return;
  event.preventDefault();
  handle.focus({ preventScroll: true });
  pendingAccountDrag = {
    handle, container, cards, from, to: from, pointerId: event.pointerId,
    startX: event.clientX, startY: event.clientY, x: event.clientX, y: event.clientY,
    scroll: accountScrollContainer(), frame: null, dx: 0, dy: 0,
  };
  attachAccountDragListeners(pendingAccountDrag);
}

function activateAccountDrag(drag) {
  for (const card of drag.cards) {
    for (const animation of card.getAnimations?.() || []) animation.cancel();
    card.style.transform = '';
  }
  drag.startScrollLeft = drag.scroll.scrollLeft;
  drag.startScrollTop = drag.scroll.scrollTop;
  const grid = drag.container.getBoundingClientRect();
  drag.gridLeft = grid.left + drag.container.clientLeft;
  drag.gridTop = grid.top + drag.container.clientTop;
  drag.baseRects = drag.cards.map((el) => {
    const rect = el.getBoundingClientRect();
    return {
      el,
      left: rect.left,
      top: rect.top,
      width: rect.width,
      height: rect.height,
      cx: rect.left + rect.width / 2,
      cy: rect.top + rect.height / 2,
    };
  });
  drag.onScroll = () => syncAccountDragPosition(drag);
  drag.scroll.addEventListener('scroll', drag.onScroll, { passive: true });
  document.body.classList.add('account-dragging-active');
  drag.container.classList.add('account-rows-sorting');
  drag.cards[drag.from].classList.add('account-row-dragging');
}

function syncAccountDragPosition(drag) {
  const dx = drag.x - drag.startX + drag.scroll.scrollLeft - drag.startScrollLeft;
  const dy = drag.y - drag.startY + drag.scroll.scrollTop - drag.startScrollTop;
  if (dx === drag.dx && dy === drag.dy) return;
  drag.dx = dx;
  drag.dy = dy;
  drag.cards[drag.from].style.transform = `translate3d(${dx}px, ${dy}px, 0) scale(1.015)`;
  markAccountDrop(drag);
}

function applyAccountDragShifts(drag) {
  const rects = drag.baseRects;
  for (let index = 0; index < rects.length; index += 1) {
    if (index === drag.from) continue;
    let slot = index;
    if (drag.to > drag.from && index > drag.from && index <= drag.to) slot = index - 1;
    else if (drag.to < drag.from && index >= drag.to && index < drag.from) slot = index + 1;
    const tx = rects[slot].left - rects[index].left;
    const ty = rects[slot].top - rects[index].top;
    rects[index].el.style.transform = tx || ty ? `translate3d(${tx}px, ${ty}px, 0)` : '';
  }
}

function accountSlotVerticalDistance(cy, rect) {
  if (cy < rect.top) return rect.top - cy;
  if (cy > rect.top + rect.height) return cy - (rect.top + rect.height);
  return 0;
}

function markAccountDrop(drag) {
  const rects = drag.baseRects;
  const base = rects[drag.from];
  const currentCx = base.cx + drag.dx;
  const currentCy = base.cy + drag.dy;
  let bestIndex = drag.to;
  let bestRowDist = Infinity;
  let bestColDist = Infinity;
  let bestCenterDist = Infinity;
  for (let index = 0; index < rects.length; index += 1) {
    const rect = rects[index];
    const rowDist = accountSlotVerticalDistance(currentCy, rect);
    const colDist = Math.abs(currentCx - rect.cx);
    const centerDist = Math.hypot(currentCx - rect.cx, currentCy - rect.cy);
    if (
      rowDist < bestRowDist - 0.5 ||
      (Math.abs(rowDist - bestRowDist) <= 0.5 && (
        colDist < bestColDist - 0.5 ||
        (Math.abs(colDist - bestColDist) <= 0.5 && centerDist < bestCenterDist)
      ))
    ) {
      bestIndex = index;
      bestRowDist = rowDist;
      bestColDist = colDist;
      bestCenterDist = centerDist;
    }
  }
  let to = bestIndex;
  if (to !== drag.to) {
    const currRect = rects[drag.to];
    const candRect = rects[to];
    const currRowDist = accountSlotVerticalDistance(currentCy, currRect);
    const sameRow = Math.abs(currRect.top - candRect.top) < Math.min(currRect.height, candRect.height) * 0.5;
    if (sameRow) {
      const currColDist = Math.abs(currentCx - currRect.cx);
      const candColDist = Math.abs(currentCx - candRect.cx);
      const hysteresis = Math.min(12, Math.min(currRect.width, candRect.width) * 0.08);
      if (candColDist + hysteresis >= currColDist) to = drag.to;
    } else {
      const currCenterDy = Math.abs(currentCy - currRect.cy);
      const candCenterDy = Math.abs(currentCy - candRect.cy);
      const hysteresis = Math.min(12, Math.min(currRect.height, candRect.height) * 0.08);
      if (bestRowDist >= currRowDist - 0.5 && candCenterDy + hysteresis >= currCenterDy) to = drag.to;
    }
  }
  if (to === drag.to) return;
  drag.to = to;
  accountDropSlot.hidden = to === drag.from;
  if (!accountDropSlot.hidden) {
    const { left, top, width, height } = rects[to];
    accountDropSlot.style.transform = `translate3d(${left - drag.gridLeft}px, ${top - drag.gridTop}px, 0)`;
    accountDropSlot.style.width = `${width}px`;
    accountDropSlot.style.height = `${height}px`;
  }
  applyAccountDragShifts(drag);
}

function scrollAccountDrag(drag) {
  drag.frame = null;
  if (state.accountDragging !== drag) return;
  const bounds = drag.scroll.getBoundingClientRect();
  const top = Math.max(0, bounds.top);
  const bottom = Math.min(window.innerHeight, bounds.bottom);
  const edge = 52;
  const distance = drag.y < top + edge ? drag.y - top - edge : Math.max(0, drag.y - bottom + edge);
  const before = drag.scroll.scrollTop;
  drag.scroll.scrollTop += Math.sign(distance) * Math.min(24, Math.ceil(Math.abs(distance) / 3));
  if (drag.scroll.scrollTop !== before) {
    syncAccountDragPosition(drag);
    drag.frame = requestAnimationFrame(() => scrollAccountDrag(drag));
  }
}

function moveAccountDrag(event) {
  const drag = state.accountDragging || pendingAccountDrag;
  if (drag?.pointerId !== event.pointerId) return;
  drag.x = event.clientX;
  drag.y = event.clientY;
  if (pendingAccountDrag === drag) {
    if (Math.hypot(drag.x - drag.startX, drag.y - drag.startY) < 6) return;
    pendingAccountDrag = null;
    state.accountDragging = drag;
    try {
      drag.handle.setPointerCapture(event.pointerId);
    } catch {
      // 某些合成事件环境不支持捕获，保留 document 级监听继续跟踪。
    }
    activateAccountDrag(drag);
  }
  syncAccountDragPosition(drag);
  if (drag.frame === null) drag.frame = requestAnimationFrame(() => scrollAccountDrag(drag));
}

function endAccountDrag(event, commit) {
  const drag = state.accountDragging || pendingAccountDrag;
  if (drag?.pointerId !== event.pointerId) return;
  if (commit && state.accountDragging === drag) {
    drag.x = event.clientX;
    drag.y = event.clientY;
    syncAccountDragPosition(drag);
  }
  finishAccountDrag(commit);
}

function finishAccountDrag(commit, repaint = true) {
  const pending = pendingAccountDrag;
  const drag = state.accountDragging;
  if (!pending && !drag) return;
  pendingAccountDrag = state.accountDragging = null;
  removeAccountDragListeners(pending || drag);
  const beforeRects = repaint && drag ? captureAccountCardRects() : null;
  const movedRowId = drag?.cards[drag.from].dataset.accountRowId;
  if (drag) {
    if (drag.frame !== null) cancelAnimationFrame(drag.frame);
    drag.scroll.removeEventListener('scroll', drag.onScroll);
    if (drag.handle.hasPointerCapture(drag.pointerId)) drag.handle.releasePointerCapture(drag.pointerId);
    document.body.classList.remove('account-dragging-active');
    drag.container.classList.remove('account-rows-sorting');
    for (const card of drag.cards) card.style.transform = '';
    drag.cards[drag.from].classList.remove('account-row-dragging');
    accountDropSlot.hidden = true;
    if (commit) reorderAccounts(drag.from, drag.to);
  }
  if (repaint && (drag || state.pendingAccountsRedraw)) {
    renderAccounts();
    animateAccountCards(beforeRects, movedRowId);
  }
  flushAccountsReload();
}

function portableAccount(account) {
  const row = clone(account);
  delete row.hash;
  if (row.server && typeof row.server.port === 'string') {
    const port = row.server.port.trim();
    if (/^\d+$/.test(port)) {
      const numeric = Number(port);
      if (Number.isSafeInteger(numeric)) row.server.port = numeric;
    }
  }
  const servers = row.extends?.['qsign-server'];
  if (Array.isArray(servers)) {
    for (const server of servers) {
      if (server && typeof server === 'object') delete server._source_index;
    }
  }
  return row;
}

function accountExportText(accounts) {
  return JSON.stringify({ account: accounts.map(portableAccount) }, null, 2);
}

function legacyCopyAccounts(text) {
  const previousFocus = document.activeElement;
  const field = element('textarea', null, { class: 'account-copy-buffer', readonly: '' });
  field.value = text;
  document.body.append(field);
  try {
    field.focus({ preventScroll: true });
    field.select();
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    field.remove();
    previousFocus?.focus({ preventScroll: true });
  }
}

async function copyAccounts(accounts) {
  closeSplitMenu();
  if (!accounts.length) return;
  const sourcePage = state.page;
  const text = accountExportText(accounts);
  const auth = state.authGeneration;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    if (auth !== state.authGeneration || state.page !== 'accounts') return;
    if (!legacyCopyAccounts(text)) {
      const dialog = $('account-copy-fallback-dialog');
      const field = $('account-copy-fallback-text');
      field.value = text;
      openDialogSmooth(dialog);
      field.focus();
      field.select();
      return;
    }
  }
  if (auth === state.authGeneration) {
    notify(t('copied_accounts', { 0: accounts.length }), { kind: 'success', page: sourcePage });
  }
}

const exportBlobUrls = new Map();

function revokeExportBlobUrls() {
  for (const [url, timer] of exportBlobUrls) {
    clearTimeout(timer);
    URL.revokeObjectURL(url);
  }
  exportBlobUrls.clear();
}

function downloadAccounts() {
  const accounts = selectedAccounts();
  if (!accounts.length) return;
  const url = URL.createObjectURL(new Blob([accountExportText(accounts)], { type: 'application/json' }));
  const timer = setTimeout(() => {
    exportBlobUrls.delete(url);
    URL.revokeObjectURL(url);
  }, 60000);
  exportBlobUrls.set(url, timer);
  const link = element('a', null, { href: url, download: 'account.json' });
  document.body.append(link);
  link.click();
  link.remove();
}

const ACCOUNT_IMPORT_MAX_BYTES = 1024 * 1024;
let accountImport = null;

function normalizeAccountId(value) {
  const text = String(value ?? '');
  const trimmed = text.trim();
  if (/^[+-]?\d+$/.test(trimmed)) return BigInt(trimmed).toString();
  return text;
}

function accountIdentity(row) {
  return JSON.stringify([normalizeAccountId(row.id), row.sdk_type, row.platform_type]);
}

function accountImportMatches() {
  return new Map(state.accounts.map((row, index) => [accountIdentity(row), { row, index }]));
}

function accountImportDiff(old, account) {
  const local = portableAccount(old);
  const ordered = (value) => JSON.stringify(value, (_, field) => {
    if (!field || typeof field !== 'object' || Array.isArray(field)) return field;
    return Object.fromEntries(Object.keys(field).sort().map((key) => [key, field[key]]));
  });
  const changed = [
    ['model_type', 'model'], ['password', 'password'], ['server', 'connection_configuration'],
    ['extends', 'extended_configuration'], ['enable', 'enabled'], ['debug', 'debug_mode'],
  ].filter(([key]) => ordered(local[key]) !== ordered(account[key])).map(([, label]) => t(label));
  return changed.length
    ? t('will_replace', { 0: changed.join(t('text_5')) })
    : t('configuration_unchanged');
}

function accountImportMessage(text, focusSource = false) {
  const message = $('account-import-error');
  message.textContent = typeof text === 'string' ? t(text) : text;
  message.hidden = !text;
  if (focusSource) {
    $('account-import-source').open = true;
    $('account-import-text').focus();
  }
}

function updateAccountImportConfirm() {
  let added = 0;
  let overwritten = 0;
  for (const entry of accountImport?.items || []) {
    if (!entry.checked) continue;
    if (entry.old) overwritten++;
    else added++;
  }
  const confirm = $('account-import-confirm');
  confirm.textContent = t('confirm_import_new_overwritten', { 0: added, 1: overwritten });
  confirm.disabled = added + overwritten === 0;
}

function clearAccountImportPreview() {
  if (accountImport) accountImport.items = [];
  $('account-import-summary').hidden = true;
  $('account-import-list').replaceChildren();
  updateAccountImportConfirm();
}

function openAccountImport() {
  const dialog = $('account-import-dialog');
  accountImport = { request: 0, items: [], duplicates: 0 };
  clearAccountImportPreview();
  $('account-import-text').value = '';
  $('account-import-source').open = false;
  accountImportMessage('reading_accounts');
  openDialogSmooth(dialog);
  return accountImport;
}

function accountImportCurrent(session, request) {
  return accountImport === session && session.request === request && $('account-import-dialog').open;
}

function renderAccountImportPreview(session, matches) {
  const list = $('account-import-list');
  list.replaceChildren();
  let added = 0;
  let duplicates = 0;
  let invalid = 0;
  for (const entry of session.items) {
    const { account, identity, error, source } = entry;
    entry.old = matches.get(identity)?.row;
    if (!account) invalid++;
    else if (entry.old) duplicates++;
    else added++;
    const item = element('li', null, { 'data-state': !account ? 'invalid' : entry.old ? 'duplicate' : 'new' });
    const title = element('label', null, { class: 'account-import-choice' });
    const select = element('input', null, { type: 'checkbox' });
    select.disabled = !account;
    select.checked = entry.checked;
    select.onchange = () => {
      entry.checked = select.checked;
      updateAccountImportConfirm();
    };
    const display = (key) => {
      const value = source?.[key];
      if (typeof value === 'number') return String(value);
      if (typeof value === 'string' && value.trim()) return value.trim();
      return '—';
    };
    title.append(
      select,
      element('span', !account ? 'invalid' : entry.old ? 'duplicate_overwrite' : 'new', { class: 'account-import-badge' }),
      element('strong', t('account', { 0: display('id') })),
    );
    item.append(title, rawElement('p', `${display('platform_type')} / ${display('sdk_type')} / ${display('model_type')}`));
    if (error || entry.old) item.append(rawElement('p', error || accountImportDiff(entry.old, account)));
    list.append(item);
  }
  const merged = session.duplicates ? t('merged_duplicates_in_this_batch', { 0: session.duplicates }) : '';
  $('account-import-counts').textContent = t(
    'total_new_duplicate_invalid',
    { 0: session.items.length + session.duplicates, 1: added, 2: duplicates, 3: invalid, 4: merged },
  );
  $('account-import-summary').hidden = false;
  $('account-import-conflict-actions').hidden = !duplicates;
  updateAccountImportConfirm();
}

async function previewAccountImport(session, text) {
  if (!session) return;
  const request = ++session.request;
  clearAccountImportPreview();
  const jsonText = text.trim();
  if (new Blob([jsonText]).size > ACCOUNT_IMPORT_MAX_BYTES) {
    accountImportMessage('the_import_exceeds_1_mb_split_it_before', true);
    return;
  }
  let payload;
  try {
    payload = JSON.parse(jsonText);
  } catch {
    accountImportMessage('the_content_is_not_valid_json_paste_the_account', true);
    return;
  }
  accountImportMessage('validating_accounts');
  try {
    // 原样提交，避免浏览器重新序列化时把长数字账号 ID 四舍五入。
    const preview = await api('/api/accounts/import/preview', { method: 'POST', jsonText });
    if (!accountImportCurrent(session, request)) return;
    const source = payload && Object.hasOwn(payload, 'payload') ? payload.payload : payload;
    const rows = Array.isArray(source) ? source : source.account || [source];
    session.duplicates = preview.batch_duplicates;
    session.items = preview.items.map((item) => ({
      account: item.account, identity: item.valid ? accountIdentity(item.account) : null,
      error: item.error, source: item.valid ? item.account : rows[item.source_index], checked: item.valid,
    }));
    renderAccountImportPreview(session, accountImportMatches());
    const valid = session.items.some((item) => item.checked);
    accountImportMessage(valid ? '' : 'no_importable_accounts_fix_the_json_and_parse', !valid);
  } catch (error) {
    if (accountImportCurrent(session, request) && !error.authHandled && !error.authObsolete) {
      accountImportMessage(t('paste_the_account_json_and_click_parse_json', { 0: error.message }), true);
    }
  }
}

async function importAccountsFromClipboard() {
  closeSplitMenu(true);
  const session = openAccountImport();
  let text;
  try {
    text = await navigator.clipboard.readText();
  } catch {
    if (accountImportCurrent(session, 0)) {
      accountImportMessage('unable_to_read_the_clipboard_paste_the_account', true);
    }
    return;
  }
  if (!accountImportCurrent(session, 0)) return;
  $('account-import-text').value = text;
  await previewAccountImport(session, text);
}

async function importAccountsFromFile(event) {
  const input = event.currentTarget;
  const file = input.files[0];
  input.value = '';
  if (!file) return;
  const session = openAccountImport();
  if (file.size > ACCOUNT_IMPORT_MAX_BYTES) {
    accountImportMessage('the_json_file_exceeds_1_mb_split_it_before', true);
    return;
  }
  let text;
  try {
    text = await file.text();
  } catch {
    if (accountImportCurrent(session, 0)) accountImportMessage('unable_to_read_the_json_file', true);
    return;
  }
  if (!accountImportCurrent(session, 0)) return;
  $('account-import-text').value = text;
  await previewAccountImport(session, text);
}

function setAccountImportConflicts(checked) {
  if (!accountImport) return;
  const inputs = $('account-import-list').querySelectorAll('input');
  accountImport.items.forEach((entry, index) => {
    if (entry.old) inputs[index].checked = entry.checked = checked;
  });
  updateAccountImportConfirm();
}

function confirmAccountImport() {
  const session = accountImport;
  if (!session) return;
  const matches = accountImportMatches();
  if (session.items.some((entry) => entry.old !== matches.get(entry.identity)?.row)) {
    renderAccountImportPreview(session, matches);
    accountImportMessage('the_account_list_changed_review_the_import');
    return;
  }
  let imported = 0;
  for (const entry of session.items) {
    if (!entry.checked) continue;
    const existing = matches.get(entry.identity);
    const account = entry.account;
    if (existing) {
      if (existing.row.hash) {
        account.hash = existing.row.hash;
        replacedAccounts.add(account);
      }
      replaceAccount(existing.index, account);
    } else {
      state.accounts.push(account);
    }
    imported++;
  }
  if (!imported) return;
  dirty();
  renderAccounts();
  $('account-import-dialog').close();
  notify(t('imported_accounts_into_the_draft', { 0: imported }), { kind: 'success' });
}

async function viewAccount(index) {
  const account = state.accounts[index];
  if (!account) return;
  const request = ++viewAccountRequest;
  const dialog = $('account-info-dialog');
  const currentRequest = () => request === viewAccountRequest && dialog.open;
  const saved = account.hash ? state.savedAccounts.find((row) => row.hash === account.hash) : null;
  const sameIdentity = Boolean(saved && !replacedAccounts.has(account) && ['id', 'sdk_type', 'platform_type'].every(
    (key) => String(saved[key] ?? '') === String(account[key] ?? ''),
  ));
  const host = String(account.server?.host ?? '').trim();
  const port = String(account.server?.port ?? '').trim();
  const endpoint = host && port ? `${host}:${port}` : host ? host : port ? `:${port}` : '';
  const details = $('account-details');
  details.replaceChildren();
  for (const [label, value] of [
    ['account_id', account.id],
    ['account_type', presetLabel(presetFor(account)) || state.schema.custom_label || 'custom'],
    ['enabled', account.enable ? 'enabled_2' : 'disabled'],
    ['connection', sameIdentity ? 'reading' : 'pending_apply'],
    ['platform', account.platform_type],
    ['SDK', account.sdk_type],
    ['model', account.model_type],
    ['connection_type', account.server?.type || '—'],
    ...(endpoint ? [['connection_address', endpoint]] : []),
    ['auto_configure_server', account.server?.auto ? 'yes' : 'no'],
    ['debug_mode', account.debug ? 'on' : 'off'],
    ['bot_hash', sameIdentity ? account.hash : 'generated_after_save_and_apply'],
  ]) {
    const valueNode = element('dd');
    const translatedValue = ['enabled', 'connection', 'auto_configure_server', 'debug_mode', 'bot_hash']
      .includes(label);
    if ((label === 'bot_hash' && sameIdentity) || label === 'connection_address') {
      valueNode.append(rawElement('code', value));
    } else {
      valueNode.textContent = translatedValue ? t(value) : value;
    }
    if (label === 'connection') {
      valueNode.id = 'account-connection';
      valueNode.setAttribute('role', 'status');
    }
    const item = element('div', null, {
      class: label === 'bot_hash' || label === 'connection_address' ? 'account-detail-item wide' : 'account-detail-item',
    });
    item.append(element('dt', window.OlivOSI18N?.t(label) || label), valueNode);
    details.append(item);
  }
  $('account-info-edit-btn').onclick = () => {
    const current = state.accounts.indexOf(account);
    dialog.close();
    if (current >= 0) editAccount(current);
  };
  $('account-info-note').hidden = !state.dirty;
  openDialogSmooth(dialog);
  if (sameIdentity) {
    const connection = $('account-connection');
    try {
      const status = await api('/api/status');
      if (!currentRequest()) return;
      connection.textContent = t({
        online: 'online',
        offline: 'offline',
        unknown: 'unknown_status',
        disabled: 'not_enabled',
      }[status.account_connections?.[account.hash]] || 'unknown_status');
    } catch (error) {
      if (!currentRequest()) return;
      connection.textContent = t('read_failed');
      throw error;
    }
  }
}
function valueAt(object, path) {
  return path.split('.').reduce((value, key) => value?.[key], object);
}
function setAt(object, path, value) {
  const parts = path.split('.');
  const key = parts.pop();
  let target = object;
  for (const part of parts) target = target[part] ||= {};
  target[key] = value;
}
const selectMenuMaxHeight = 320;
const selectMenuGap = 4;
const selectMenuViewportGap = 8;
const selectMenuState = {
  select: null,
  menu: null,
  list: null,
  search: null,
  items: [],
  activeIndex: -1,
  typeahead: '',
  lastTypeaheadAt: 0,
  sequence: 0,
};

function selectMenuLabel(select) {
  const aria = select.getAttribute('aria-label');
  if (aria) return aria;
  const label = select.labels && select.labels[0];
  if (!label) return t('options_2');
  const localized = label.querySelector('[data-i18n]');
  if (localized) return localized.textContent.trim() || t('options_2');
  const text = Array.from(label.childNodes)
    .filter((node) => node.nodeType === Node.TEXT_NODE)
    .map((node) => node.textContent)
    .join(' ')
    .trim();
  return text || t('options_2');
}

function selectMenuHost(select) {
  return select.closest('dialog[open]') || document.body;
}

function enhanceSelect(select) {
  if (!select || select.multiple || select.dataset.customSelectReady === '1') return;
  if (select.closest('.select-shell')) return;
  select.dataset.customSelectReady = '1';
  const shell = element('span', null, { class: 'select-shell' });
  const chevron = element('span', null, { class: 'select-chevron', 'aria-hidden': 'true' });
  select.parentNode.insertBefore(shell, select);
  shell.append(select, chevron);
  select.setAttribute('aria-haspopup', 'listbox');
  select.setAttribute('aria-expanded', 'false');
  const toggleMenu = () => {
    if (selectMenuState.select === select) closeSelectMenu(true);
    else openSelectMenu(select);
  };
  select.addEventListener('pointerdown', (event) => {
    // Block the native picker without treating the start of a touch scroll as activation.
    event.preventDefault();
  });
  select.addEventListener('click', (event) => {
    event.preventDefault();
    if (!select.disabled) toggleMenu();
  });
  select.addEventListener('keydown', handleSelectKeydown);
  const label = select.labels && select.labels[0];
  if (label) {
    label.addEventListener('click', (event) => {
      if (select.contains(event.target) || select.disabled) return;
      event.preventDefault();
      toggleMenu();
    });
  }
}

function enhanceSelects(root = document) {
  root.querySelectorAll('select:not([multiple])').forEach(enhanceSelect);
}

function appendSelectMenuItem(menu, items, option, index, groupDisabled) {
  const disabled = groupDisabled || option.disabled;
  const item = element('div', null, {
    id: `${menu.id}-option-${index}`,
    class: 'select-menu-option',
    role: 'option',
    'aria-selected': String(option.selected),
    'aria-disabled': String(disabled),
  });
  item.append(element('span', option.textContent.trim() || option.value || 'blank_option', {
    class: 'select-menu-option-label',
  }));
  if (option.dataset.detail) {
    item.append(element('span', option.dataset.detail, { class: 'select-menu-option-detail' }));
  }
  menu.append(item);
  const entry = { option, element: item, disabled };
  const itemIndex = items.length;
  items.push(entry);
  if (disabled) return;
  item.addEventListener('pointermove', () => {
    if (selectMenuState.activeIndex !== itemIndex) setSelectActiveIndex(itemIndex);
  });
  item.addEventListener('click', () => chooseSelectMenuItem(entry));
}

function openSelectMenu(select) {
  if (!select || select.disabled) return;
  closeSelectMenu();
  closeSplitMenu();
  select.focus({ preventScroll: true });
  const id = `customSelectMenu${++selectMenuState.sequence}`;
  const menu = element('div', null, { class: 'select-menu' });
  const searchable = select.hasAttribute('data-searchable');
  const list = searchable ? element('div', null, { class: 'select-menu-list' }) : menu;
  list.id = id;
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', selectMenuLabel(select));
  let search = null;
  if (searchable) {
    menu.classList.add('select-menu-searchable');
    search = element('input', null, {
      type: 'search', role: 'combobox', autocomplete: 'off',
      placeholder: 'search_city_or_timezone_id', 'aria-label': 'search_timezones',
      'aria-autocomplete': 'list', 'aria-expanded': 'true', 'aria-controls': id,
    });
    search.addEventListener('input', filterSelectMenu);
    search.addEventListener('keydown', handleSelectSearchKeydown);
    menu.append(search, list, element('p', 'no_matching_timezone_found', { class: 'select-menu-empty', hidden: '' }));
  }
  const items = [];
  let optionIndex = 0;
  Array.from(select.children).forEach((child) => {
    if (child.tagName === 'OPTGROUP') {
      list.append(element('div', child.label || '', {
        class: 'select-menu-group',
        role: 'presentation',
      }));
      Array.from(child.children).forEach((option) => {
        if (option.tagName !== 'OPTION') return;
        appendSelectMenuItem(list, items, option, optionIndex, child.disabled);
        optionIndex += 1;
      });
      return;
    }
    if (child.tagName === 'OPTION') {
      appendSelectMenuItem(list, items, child, optionIndex, false);
      optionIndex += 1;
    }
  });
  menu.addEventListener('pointerdown', (event) => {
    if (!searchable || event.target.closest('[role="option"]')) event.preventDefault();
  });
  menu.style.visibility = 'hidden';
  selectMenuHost(select).append(menu);
  selectMenuState.select = select;
  selectMenuState.menu = menu;
  selectMenuState.list = list;
  selectMenuState.search = search;
  selectMenuState.items = items;
  selectMenuState.activeIndex = -1;
  select.classList.add('select-menu-open');
  select.setAttribute('aria-expanded', 'true');
  select.setAttribute('aria-controls', id);
  positionSelectMenu();
  // 入场方向只在打开时确定；搜索缩短列表时可翻转位置，但不重播透明入场。
  menu.classList.toggle('enter-from-above', menu.classList.contains('opens-above'));
  const selectedIndex = items.findIndex((item) => item.option.selected && !item.disabled);
  setSelectActiveIndex(selectedIndex >= 0 ? selectedIndex : firstEnabledSelectItem());
  menu.style.visibility = '';
  if (search) search.focus({ preventScroll: true });
  document.addEventListener('pointerdown', handleSelectOutsidePointerDown, true);
  document.addEventListener('focusin', handleSelectFocusChange, true);
  window.addEventListener('resize', positionSelectMenu);
  window.addEventListener('scroll', handleSelectViewportScroll, true);
  window.addEventListener('blur', handleSelectWindowBlur);
}

function setSelectActiveIndex(index) {
  if (!selectMenuState.menu) return;
  const item = selectMenuState.items[index];
  if (index !== -1 && (!item || item.disabled || item.element.hidden)) return;
  selectMenuState.activeIndex = index;
  selectMenuState.items.forEach((entry, entryIndex) => {
    entry.element.dataset.active = String(entryIndex === index);
  });
  const focusTarget = selectMenuState.search || selectMenuState.select;
  if (!item) {
    focusTarget.removeAttribute('aria-activedescendant');
    return;
  }
  focusTarget.setAttribute('aria-activedescendant', item.element.id);
  const menu = selectMenuState.list;
  const itemTop = item.element.offsetTop;
  const itemBottom = itemTop + item.element.offsetHeight;
  if (itemTop < menu.scrollTop) menu.scrollTop = itemTop;
  else if (itemBottom > menu.scrollTop + menu.clientHeight) {
    menu.scrollTop = itemBottom - menu.clientHeight;
  }
}

function moveSelectActive(delta) {
  const items = selectMenuState.items;
  if (!items.length) return;
  let index = selectMenuState.activeIndex;
  for (let count = 0; count < items.length; count += 1) {
    index = index < 0 && delta < 0 ? items.length - 1 : (index + delta + items.length) % items.length;
    if (!items[index].disabled && !items[index].element.hidden) {
      setSelectActiveIndex(index);
      return;
    }
  }
}

function firstEnabledSelectItem() {
  return selectMenuState.items.findIndex((item) => !item.disabled && !item.element.hidden);
}

function lastEnabledSelectItem() {
  for (let index = selectMenuState.items.length - 1; index >= 0; index -= 1) {
    if (!selectMenuState.items[index].disabled) return index;
  }
  return -1;
}

function chooseSelectMenuItem(item) {
  const select = selectMenuState.select;
  if (!select || !item || item.disabled || !select.contains(item.option)) return;
  const changed = select.selectedIndex !== item.option.index;
  select.selectedIndex = item.option.index;
  closeSelectMenu(true);
  if (changed) select.dispatchEvent(new Event('change', { bubbles: true }));
}

function filterSelectMenu() {
  const { search, items, list, menu } = selectMenuState;
  const words = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  for (const item of items) {
    const { option } = item;
    const text = `${option.textContent} ${option.value}`.toLowerCase();
    item.element.hidden = !words.every((word) => text.includes(word));
  }
  list.querySelectorAll('.select-menu-group').forEach((group) => { group.hidden = words.length > 0; });
  const first = firstEnabledSelectItem();
  menu.querySelector('.select-menu-empty').hidden = first >= 0;
  list.scrollTop = 0;
  positionSelectMenu();
  setSelectActiveIndex(first);
}

function handleSelectSearchKeydown(event) {
  if (event.isComposing) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    moveSelectActive(event.key === 'ArrowDown' ? 1 : -1);
  } else if (event.key === 'Enter') {
    event.preventDefault();
    chooseSelectMenuItem(selectMenuState.items[selectMenuState.activeIndex]);
  } else if (event.key === 'Escape') {
    event.preventDefault();
    closeSelectMenu(true);
  } else if (event.key === 'Tab') {
    closeSelectMenu(true);
  }
}

function handleSelectKeydown(event) {
  const select = event.currentTarget;
  if (select.disabled || event.isComposing) return;
  const open = selectMenuState.select === select;
  if (!open) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      openSelectMenu(select);
      moveSelectActive(event.key === 'ArrowDown' ? 1 : -1);
    } else if (event.key === 'Enter' || event.key === ' ' || event.key === 'F4') {
      event.preventDefault();
      openSelectMenu(select);
    }
    return;
  }
  if (event.key === 'Escape' || event.key === 'F4') {
    event.preventDefault();
    closeSelectMenu(true);
  } else if (event.key === 'Tab') {
    closeSelectMenu();
  } else if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    const item = selectMenuState.items[selectMenuState.activeIndex];
    if (item && !item.disabled) chooseSelectMenuItem(item);
  } else if (event.key === 'ArrowDown') {
    event.preventDefault();
    moveSelectActive(1);
  } else if (event.key === 'ArrowUp') {
    event.preventDefault();
    moveSelectActive(-1);
  } else if (event.key === 'Home') {
    event.preventDefault();
    setSelectActiveIndex(firstEnabledSelectItem());
  } else if (event.key === 'End') {
    event.preventDefault();
    setSelectActiveIndex(lastEnabledSelectItem());
  } else if (event.key === 'PageDown') {
    event.preventDefault();
    moveSelectActive(5);
  } else if (event.key === 'PageUp') {
    event.preventDefault();
    moveSelectActive(-5);
  } else if (event.key.length === 1 && !event.altKey && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    typeaheadSelectItem(event.key);
  }
}

function typeaheadSelectItem(character) {
  const now = Date.now();
  if (now - selectMenuState.lastTypeaheadAt > 700) selectMenuState.typeahead = '';
  selectMenuState.lastTypeaheadAt = now;
  selectMenuState.typeahead += character.toLocaleLowerCase();
  const query = selectMenuState.typeahead;
  const items = selectMenuState.items;
  const start = selectMenuState.activeIndex >= 0
    ? (selectMenuState.activeIndex + 1) % items.length
    : 0;
  for (let offset = 0; offset < items.length; offset += 1) {
    const index = (start + offset) % items.length;
    const item = items[index];
    if (!item.disabled && item.option.textContent.trim().toLocaleLowerCase().startsWith(query)) {
      setSelectActiveIndex(index);
      return;
    }
  }
}

function positionSelectMenu() {
  const select = selectMenuState.select;
  const menu = selectMenuState.menu;
  if (!select || !menu || !document.contains(select)) {
    closeSelectMenu();
    return;
  }
  const rect = select.getBoundingClientRect();
  if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
    closeSelectMenu();
    return;
  }
  const maxWidth = Math.max(0, window.innerWidth - selectMenuViewportGap * 2);
  const width = Math.min(Math.max(rect.width, selectMenuState.search ? 260 : 168), maxWidth);
  const left = Math.min(
    Math.max(rect.left, selectMenuViewportGap),
    Math.max(selectMenuViewportGap, window.innerWidth - width - selectMenuViewportGap),
  );
  menu.style.width = `${Math.round(width)}px`;
  menu.style.left = `${Math.round(left)}px`;
  menu.style.maxHeight = `${Math.min(selectMenuMaxHeight, Math.max(80, window.innerHeight - 16))}px`;
  menu.style.top = '0px';
  const list = selectMenuState.list;
  const naturalHeight = menu.scrollHeight + (list === menu ? 0 : list.scrollHeight - list.clientHeight);
  const availableBelow = window.innerHeight - rect.bottom - selectMenuGap - selectMenuViewportGap;
  const availableAbove = rect.top - selectMenuGap - selectMenuViewportGap;
  const height = Math.min(naturalHeight, selectMenuMaxHeight);
  const opensAbove = availableBelow < height && availableAbove > availableBelow;
  const finalHeight = Math.max(0, Math.min(height, opensAbove ? availableAbove : availableBelow));
  menu.style.maxHeight = `${Math.min(selectMenuMaxHeight, finalHeight)}px`;
  const top = opensAbove ? rect.top - selectMenuGap - finalHeight : rect.bottom + selectMenuGap;
  menu.style.top = `${Math.round(Math.max(selectMenuViewportGap, top))}px`;
  menu.classList.toggle('opens-above', opensAbove);
  // 边框盒会带来 2px 差值，只有内容确实溢出时才启用滚动。
  menu.classList.toggle('is-scrollable', menu.scrollHeight > menu.clientHeight + 2);
}

function handleSelectOutsidePointerDown(event) {
  const select = selectMenuState.select;
  const menu = selectMenuState.menu;
  if (!select || !menu) return;
  if (event.target === select || select.contains(event.target) || menu.contains(event.target)) return;
  if (select.labels?.[0]?.contains(event.target)) return;
  closeSelectMenu();
}

function handleSelectViewportScroll(event) {
  if (event.target === selectMenuState.menu || event.target === selectMenuState.list) return;
  positionSelectMenu();
}

function handleSelectFocusChange(event) {
  const select = selectMenuState.select;
  const menu = selectMenuState.menu;
  if (!select || !menu) return;
  if (event.target !== select && !menu.contains(event.target)) closeSelectMenu();
}

function handleSelectWindowBlur() {
  closeSelectMenu();
}

function closeSelectMenu(focusSelect = false, { immediate = false } = {}) {
  const select = selectMenuState.select;
  const menu = selectMenuState.menu;
  if (select) {
    select.classList.remove('select-menu-open');
    select.setAttribute('aria-expanded', 'false');
    select.removeAttribute('aria-controls');
    select.removeAttribute('aria-activedescendant');
  }
  selectMenuState.select = null;
  selectMenuState.menu = null;
  selectMenuState.list = null;
  selectMenuState.search = null;
  selectMenuState.items = [];
  selectMenuState.activeIndex = -1;
  selectMenuState.typeahead = '';
  selectMenuState.lastTypeaheadAt = 0;
  document.removeEventListener('pointerdown', handleSelectOutsidePointerDown, true);
  document.removeEventListener('focusin', handleSelectFocusChange, true);
  window.removeEventListener('resize', positionSelectMenu);
  window.removeEventListener('scroll', handleSelectViewportScroll, true);
  window.removeEventListener('blur', handleSelectWindowBlur);
  if (menu?.parentNode) {
    const ms = immediate || document.hidden ? 0 : motionMs(140);
    if (ms === 0) {
      cancelMotion(menu);
      menu.remove();
    } else {
      cancelMotion(menu);
      menu.style.pointerEvents = 'none';
      menu.classList.add('is-closing');
      const removeMenu = () => {
        cancelMotion(menu);
        menu.remove();
      };
      const onEnd = (event) => {
        if (event.target === menu) removeMenu();
      };
      motionCleanupHandlers.set(menu, onEnd);
      menu.addEventListener('animationend', onEnd);
      const timer = window.setTimeout(removeMenu, ms + 24);
      motionTimers.set(menu, timer);
    }
  }
  if (focusSelect && select && !select.disabled) select.focus({ preventScroll: true });
}

function initializeSelectMenus() {
  enhanceSelects(document);
  document.querySelectorAll('dialog').forEach((dialog) => {
    dialog.addEventListener('close', () => {
      cancelMotion(dialog);
      dialog.classList.remove('is-closing');
      closeSelectMenu(false, { immediate: true });
    });
  });
}

function options(select, values, selected) {
  select.replaceChildren();
  for (const item of values) {
    const value = item && typeof item === 'object' ? item.value : item;
    const label = item && typeof item === 'object' ? item.label : item;
    select.append(element('option', label, { value }));
  }
  const selectedValue = selected && typeof selected === 'object' ? selected.value : selected;
  if (selectedValue !== undefined && values.some((item) => (
    item && typeof item === 'object' ? item.value : item
  ) === selectedValue)) select.value = selectedValue;
}
function presetLabel(preset) {
  return preset ? (preset.label || preset.title) : '';
}
function presetFor(row) {
  return state.schema.presets.find(
    (p) =>
      p.sdk_type === row.sdk_type &&
      p.platform_type === row.platform_type &&
      p.model_type === row.model_type &&
      p.server.auto === row.server.auto &&
      p.server.type === row.server.type,
  );
}
function accountTypeSegments(preset) {
  const raw = String(preset.title || '').split('/');
  const localized = String(preset.label || preset.title || '').split('/');
  const labels = localized.length === raw.length ? localized : raw;
  return raw.map((value, index) => ({ value, label: labels[index] || value }));
}
function accountTypeTree() {
  const roots = [];
  const children = new Map();
  for (const preset of state.schema.presets) {
    const segments = accountTypeSegments(preset);
    segments.forEach((segment, depth) => {
      const prefix = segments.slice(0, depth).map((item) => item.value).join('/');
      const items = depth === 0 ? roots : (children.get(prefix) || []);
      if (depth > 0) children.set(prefix, items);
      if (!items.some((item) => item.value === segment.value)) items.push(segment);
    });
  }
  return { roots, children };
}
function presetForTitle(title) {
  return state.schema.presets.find((preset) => preset.title === title);
}
function resolveAccountTypePath(parts, tree) {
  const values = [...parts];
  while (values.length) {
    const title = values.join('/');
    const preset = presetForTitle(title);
    if (preset) return preset;
    const options = tree.children.get(title);
    if (!options || !options.length) return null;
    values.push(options[0].value);
  }
  return null;
}
function renderAccountTypeLevels() {
  const container = $('account-type-levels');
  if (!container) return;
  const tree = accountTypeTree();
  const customLabel = state.schema.custom_label || t('custom');
  const rootOptions = [...tree.roots, { value: 'custom', label: customLabel }];
  const levels = [];
  const preset = state.accountTypeCustom ? null : presetFor(state.draft);
  const path = preset ? preset.title.split('/') : [];
  if (!path.length) {
    levels.push({ options: rootOptions, value: 'custom' });
  } else {
    levels.push({ options: rootOptions, value: path[0] });
    for (let depth = 1; depth <= path.length; depth += 1) {
      const prefix = path.slice(0, depth).join('/');
      const children = tree.children.get(prefix);
      if (!children || !children.length) break;
      const base = Boolean(presetForTitle(prefix));
      levels.push({
        options: base
          ? [{ value: '__current__', label: t('keep_current') }, ...children]
          : children,
        value: depth < path.length ? path[depth] : '__current__',
      });
    }
  }
  container.replaceChildren();
  levels.forEach((level, index) => {
    const wrapper = element('div', null, { class: 'account-type-level' });
    const select = element('select', null, {
      id: `account-type-level-${index + 1}`,
      'aria-label': `${t('account_type')} ${index + 1}`,
    });
    options(select, level.options, level.value);
    wrapper.append(select);
    container.append(wrapper);
    enhanceSelect(select);
    select.addEventListener('change', () => {
      try {
        changeAccountTypeLevel(index + 1, select);
      } catch (error) {
        notifyError(error);
      }
    });
  });
}
function changeAccountTypeLevel(level, select) {
  collectFields();
  const container = $('account-type-levels');
  if (level === 1 && select.value === 'custom') {
    state.accountTypeCustom = true;
    const details = $('account-form').querySelector('details.options-disclosure');
    if (details) details.open = true;
    renderAccountTypeLevels();
    renderAccountFields();
    return;
  }
  const parts = [];
  for (let index = 1; index < level; index += 1) {
    const node = $(`account-type-level-${index}`);
    if (node) parts.push(node.value);
  }
  if (select.value !== '__current__') parts.push(select.value);
  const preset = resolveAccountTypePath(parts, accountTypeTree());
  if (preset) {
    state.accountTypeCustom = false;
    Object.assign(state.draft, {
      sdk_type: preset.sdk_type,
      platform_type: preset.platform_type,
      model_type: preset.model_type,
    });
    Object.assign(state.draft.server, preset.server);
  } else {
    state.accountTypeCustom = true;
  }
  syncHierarchy();
  $('account-auto').checked = state.draft.server.auto;
  $('account-server-type').value = state.draft.server.type;
  renderAccountTypeLevels();
  renderAccountFields();
  const target = $(`account-type-level-${Math.min(level, container.children.length)}`);
  if (target) target.focus({ preventScroll: true });
}
let activeSplitMenu = null;

function closeSplitMenu(restoreFocus = false, { immediate = false } = {}) {
  if (!activeSplitMenu) return;
  const menu = activeSplitMenu.querySelector('.account-split-menu');
  const toggle = activeSplitMenu.querySelector('.account-split-toggle');
  activeSplitMenu = null;
  toggle.setAttribute('aria-expanded', 'false');
  hideWithMotion(menu, { durationMs: 140, immediate });
  if (restoreFocus) toggle.focus();
}

function positionSplitMenu(split) {
  const menu = split.querySelector('.account-split-menu');
  if (!menu || menu.hidden) return;
  // 用不含滚动条的可视宽度收口菜单宽度，与下面的夹取范围保持一致。
  const visibleWidth = document.documentElement.clientWidth;
  menu.style.maxWidth = `${Math.max(0, visibleWidth - 16)}px`;
  const anchor = split.getBoundingClientRect();
  const viewportRight = visibleWidth - 8;
  const rightAligned = anchor.width - menu.offsetWidth;
  menu.style.left = `${Math.max(8 - anchor.left, Math.min(rightAligned, viewportRight - anchor.left - menu.offsetWidth))}px`;
}

function openSplitMenu(split, edge = null) {
  const toggle = split.querySelector('.account-split-toggle');
  if (toggle.disabled) return;
  closeSelectMenu();
  closeSplitMenu(false, { immediate: true });
  const menu = split.querySelector('.account-split-menu');
  activeSplitMenu = split;
  cancelMotion(menu);
  menu.classList.remove('is-closing');
  menu.hidden = false;
  positionSplitMenu(split);
  toggle.setAttribute('aria-expanded', 'true');
  const checked = edge === null && menu.querySelector('[aria-checked="true"]');
  (checked || (edge === 'last' ? menu.lastElementChild : menu.firstElementChild)).focus();
}
// 菜单开着时视口尺寸变化（转屏/分屏拖拽）重算宽度上限与位置，避免沿用旧上限。
window.addEventListener('resize', () => {
  if (activeSplitMenu) positionSplitMenu(activeSplitMenu);
});

function editAccount(index) {
  closeSplitMenu();
  state.editing = index;
  state.draft =
    index === null
      ? {
          id: '',
          password: '',
          sdk_type: 'onebot',
          platform_type: 'qq',
          model_type: 'napcat_show_new',
          server: { auto: true, type: 'post', host: '', port: '', access_token: '' },
          extends: {},
          enable: true,
          debug: false,
        }
      : clone(state.accounts[index]);
  const row = state.draft;
  (row.extends['qsign-server'] || []).forEach((item, i) => {
    item._source_index = i;
  });
  $('account-title').textContent = t(index === null ? 'new_account' : 'edit_account');
  $('account-error').textContent = '';
  $('account-status').textContent = '';
  state.accountTypeCustom = !presetFor(row);
  options($('account-server-type'), state.schema.server_types, row.server.type);
  $('account-auto').checked = row.server.auto;
  $('account-debug').checked = row.debug;
  if (state.accountTypeCustom) {
    const details = $('account-form').querySelector('details.options-disclosure');
    if (details) details.open = true;
  }
  syncHierarchy();
  renderAccountTypeLevels();
  renderAccountFields();
  openDialogSmooth($('account-dialog'));
}
function syncHierarchy() {
  const row = state.draft;
  const hierarchy = state.schema.hierarchy;
  // 保留已有的历史型号，即使新版本元数据已不再列出。
  const sdks = [...new Set([...Object.keys(hierarchy), row.sdk_type])];
  options($('account-sdk'), sdks, row.sdk_type);
  const platforms = [
    ...new Set([...Object.keys(hierarchy[row.sdk_type] || {}), row.platform_type]),
  ];
  options($('account-platform'), platforms, row.platform_type);
  const models = [
    ...new Set([...(hierarchy[row.sdk_type]?.[row.platform_type] || []), row.model_type]),
  ];
  options($('account-model'), models, row.model_type);
}
function collectFields() {
  const row = state.draft;
  document
    .querySelectorAll('#account-form [data-field]')
    .forEach((input) => setAt(row, input.dataset.field, input.value));
  row.server.type = $('account-server-type').value;
  row.server.auto = $('account-auto').checked;
  row.debug = $('account-debug').checked;
  const extra = JSON.parse($('account-extends').value || '{}');
  if (!extra || typeof extra !== 'object' || Array.isArray(extra))
    throw new Error(t('extends_must_be_a_json_object'));
  row.extends = { ...row.extends, ...extra };
  document.querySelectorAll('#account-form [data-extend]').forEach((input) => {
    row.extends[input.dataset.extend] = input.value;
  });
  if (!$('qsign-fields').hidden) {
    row.extends['qsign-server-protocal'] = $('qsign-protocol').value;
    row.extends['qsign-server'] = [...$('qsign-rows').children]
      .map((node) => ({
        addr: node.querySelector('[data-qsign="addr"]').value,
        key: node.querySelector('[data-qsign="key"]').value,
        _source_index: Number(node.dataset.source),
      }))
      .filter((item) => item.addr || item.key);
  }
}
function fieldInput(field, parent, attribute = 'data-field') {
  const label = element('label', field.label || field.title);
  const input = element('input', null, { [attribute]: field.name, autocomplete: 'off' });
  const secret = /password|token|secret|key$|cookie|authorization/i.test(field.name);
  input.type = secret ? 'password' : 'text';
  input.value =
    (attribute === 'data-field'
      ? valueAt(state.draft, field.name)
      : state.draft.extends[field.name]) ?? '';
  if (field.name === 'id')
    input.addEventListener('input', () => {
      if (!$('webhook-fields').hidden) refreshWebhook().catch(notifyError);
    });
  label.append(input);
  if (secret || input.value === '********') {
    input.type = 'password';
    addSecretToggle(input);
  }
  parent.append(label);
}

function addSecretToggle(input) {
  const wrapper = element('span', null, { class: 'secret-input' });
  input.replaceWith(wrapper);
  const eye = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [name, value] of Object.entries({
    viewBox: '0 0 24 24',
    width: '20',
    height: '20',
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': '2',
    'aria-hidden': 'true',
  })) {
    eye.setAttribute(name, value);
  }
  const outline = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  outline.setAttribute('d', 'M2 12s3-7 10-7 10 7 10 7-3 7-10 7S2 12 2 12Z');
  const pupil = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
  pupil.setAttribute('cx', '12');
  pupil.setAttribute('cy', '12');
  pupil.setAttribute('r', '3');
  const slash = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  slash.setAttribute('d', 'm3 3 18 18');
  eye.append(outline, pupil);
  const toggle = button('', () => {
    const visible = input.type === 'password';
    input.type = visible ? 'text' : 'password';
    eye.replaceChildren(outline, visible ? slash : pupil);
    const action = t(visible ? 'hide_content' : 'show_content');
    toggle.setAttribute('aria-label', action);
    toggle.title = action;
  });
  toggle.className = 'secret-toggle';
  toggle.append(eye);
  toggle.setAttribute('aria-label', t('show_content'));
  toggle.title = t('show_content');
  wrapper.append(input, toggle);
}

addSecretToggle($('token'));
function renderAccountFields() {
  const preset = state.accountTypeCustom ? null : presetFor(state.draft);
  const fields = preset?.fields || state.schema.fields;
  $('account-manual-fields').hidden = !state.accountTypeCustom;
  $('account-fields').replaceChildren();
  $('account-extra-fields').replaceChildren();
  fields.forEach((field) => fieldInput(field, $('account-fields')));
  for (const field of state.schema.fields.filter(
    (field) => !fields.some((visible) => visible.name === field.name),
  ))
    fieldInput(field, $('account-extra-fields'));
  (preset?.extends || []).forEach((field) => fieldInput(field, $('account-fields'), 'data-extend'));
  $('account-note').textContent = preset?.note_label || preset?.note || '';
  $('account-qr-bind-bar').hidden = !(
    state.draft.sdk_type === 'qqGuildv2_link' && state.draft.platform_type === 'qqGuild'
  );
  const extra = clone(state.draft.extends);
  for (const field of preset?.extends || []) delete extra[field.name];
  if (preset?.qsign) {
    delete extra['qsign-server'];
    delete extra['qsign-server-protocal'];
  }
  $('account-extends').value = JSON.stringify(extra, null, 2);
  $('webhook-fields').hidden = !(
    state.draft.sdk_type === 'qqGuildv2_link' && state.draft.server.type === 'post'
  );
  if (!$('webhook-fields').hidden) refreshWebhook().catch(notifyError);
  $('qsign-fields').hidden = !preset?.qsign;
  options(
    $('qsign-protocol'),
    state.schema.qsign_protocols.map((protocol) => ({
      value: protocol,
      label: state.schema.qsign_protocol_labels?.[protocol] || protocol,
    })),
    state.draft.extends['qsign-server-protocal'] || 'AstralQsign',
  );
  renderQsign();
}
function renderQsign() {
  const rows = state.draft.extends['qsign-server'] || [];
  $('qsign-rows').replaceChildren();
  const local = $('qsign-protocol').value === 'AstralQsign';
  $('qsign-local-note').hidden = !local;
  $('qsign-rows').hidden = local;
  $('qsign-add').hidden = local;
  rows.forEach((entry, index) => {
    const row = element('div', null, {
      class: 'qsign-row',
      'data-source': entry._source_index ?? -1,
    });
    for (const [key, title] of [
      ['addr', 'address'],
      ['key', 'KEY'],
    ]) {
      const label = element('label', title);
      const input = element('input', null, {
        'data-qsign': key,
        type: key === 'key' ? 'password' : 'text',
        autocomplete: 'off',
      });
      input.value = entry[key] || '';
      label.append(input);
      if (key === 'key') addSecretToggle(input);
      row.append(label);
    }
    row.append(
      button('remove', () => {
        collectFields();
        state.draft.extends['qsign-server'].splice(index, 1);
        renderQsign();
      }),
    );
    $('qsign-rows').append(row);
  });
  $('qsign-add').disabled = rows.length >= state.schema.qsign_limit;
}
let webhookGeneration = 0;
async function refreshWebhook() {
  const generation = ++webhookGeneration;
  const accountId = document.querySelector('#account-form [data-field="id"]')?.value || '';
  const data = await api(`/api/accounts/webhook?id=${encodeURIComponent(accountId)}`);
  if (generation !== webhookGeneration) return;
  $('webhook-url').value = data.url;
  $('webhook-cert').textContent = t('place_the_certificate_in', {
    0: data.certdir, 1: accountId || '{AppID}',
  });
}
async function copyWebhook() {
  const sourcePage = state.page;
  await refreshWebhook();
  try {
    await navigator.clipboard.writeText($('webhook-url').value);
  } catch {
    $('webhook-url').select();
    if (!document.execCommand('copy')) throw new Error(t('copy_failed_copy_the_callback_url_manually'));
  }
  notify(t('callback_url_copied'), { kind: 'success', page: sourcePage });
}
async function createScannedAccount(credentials, options = {}) {
  const sourcePage = state.page;
  const items = Array.isArray(credentials) ? credentials : [credentials];
  const addedIds = [];
  const updatedIds = [];
  const skippedIds = [];
  for (const { app_id, app_secret } of items) {
    const account = clone(state.schema.qqguild_qr_account);
    const existing = state.accounts.find((row) => row.sdk_type === account.sdk_type &&
      row.platform_type === account.platform_type && String(row.id) === String(app_id));
    if (existing) {
      const confirmed = options.confirmDuplicate
        ? await options.confirmDuplicate(app_id)
        : confirm(t('account_already_exists_update_only_the', { 0: app_id }));
      if (!confirmed) {
        skippedIds.push(app_id);
        continue;
      }
      existing.server.access_token = app_secret;
      updatedIds.push(app_id);
    } else {
      account.id = app_id;
      account.server.access_token = app_secret;
      state.accounts.push(account);
      addedIds.push(app_id);
    }
  }
  options.beforeSave?.();
  if (!addedIds.length && !updatedIds.length) {
    if (skippedIds.length) {
      notify(t('account_already_exists_existing_configuration', {
        0: skippedIds.join(t('text_5')),
      }), { reveal: true, kind: 'warning', page: sourcePage });
    }
    return;
  }
  dirty();
  renderAccounts();
  const saved = await saveAccounts({ notifySuccess: false });
  if (!saved) return;
  const parts = [];
  if (addedIds.length) {
    parts.push(t('added_and_enabled_qq_official_account', { 0: addedIds.join(t('text_5')) }));
  }
  if (updatedIds.length) {
    parts.push(t('updated_and_saved_appsecret_for_account', { 0: updatedIds.join(t('text_5')) }));
  }
  if (skippedIds.length) parts.push(t('skipped', { 0: skippedIds.join(t('text_5')) }));
  notify(t('connection_settings_are_updating_live', { 0: parts.join(t('text_7')) }), {
    reveal: true,
    kind: 'success',
    page: sourcePage,
  });
}

function fillScannedAccount(credentials) {
  const items = Array.isArray(credentials) ? credentials : [credentials];
  const { app_id, app_secret } = items[0];
  const extraIds = items.slice(1).map((item) => item.app_id);
  if (!$('account-dialog').open || $('account-qr-bind-bar').hidden) return;
  const form = $('account-form');
  form.querySelector('[data-field="id"]').value = state.draft.id = app_id;
  form.querySelector('[data-field="server.access_token"]').value = state.draft.server.access_token = app_secret;
  const multipleHint = extraIds.length
    ? t('the_scan_returned_multiple_bots_only_was_filled', {
      0: app_id, 1: extraIds.join(t('text_5')),
    })
    : '';
  const showFilled = (instruction) => {
    $('account-error').textContent = '';
    $('account-status').textContent = t('credentials_filled_then_click_ok', {
      0: instruction, 1: multipleHint,
    });
  };
  if (state.draft.server.type === 'post') {
    showFilled(t('verify_the_webhook_callback_url'));
    return refreshWebhook();
  }
  if (state.draft.server.type !== 'websocket') {
    showFilled(t('verify_the_connection_type'));
    return;
  }
  const port = form.querySelector('[data-field="server.port"]');
  const intents = state.draft.model_type.endsWith('intents');
  const number = port.value.trim();
  if ((intents && !number) || (number && (!/^\d+$/.test(number) || (!intents && Number(number) > 65535)))) {
    showFilled(t(intents ? 'enter_valid_intents' : 'verify_the_port'));
    if (port.closest('details')) port.closest('details').open = true;
    port.focus();
    return;
  }
  showFilled(t('verify_the_account_configuration'));
}

async function saveAccounts(options = {}) {
  if (!state.dirty || state.accountOperation || state.accountDragging || pendingAccountDrag) return false;
  const notifySuccess = options.notifySuccess !== false;
  const sourcePage = state.page;
  const auth = state.authGeneration;
  setAccountOperation(true);
  const submittedGeneration = state.accountEditGeneration;
  try {
    const accounts = clone(state.accounts);
    const replaceHashes = state.accounts.filter((row) => row.hash && replacedAccounts.has(row)).map((row) => row.hash);
    for (const row of accounts) {
      if (row.password === '********') delete row.password;
      if (row.server.access_token === '********') delete row.server.access_token;
    }
    const body = { account: accounts, revision: state.revision };
    if (replaceHashes.length) body.replace_hashes = replaceHashes;
    const result = await api('/api/accounts', {
      method: 'POST',
      body,
    });
    state.savedAccounts = clone(result.account);
    state.revision = result.revision;
    const current = state.accountEditGeneration === submittedGeneration;
    if (current) {
      if (accountDeleteRequest) {
        const index = state.accounts.indexOf(accountDeleteRequest.account);
        accountDeleteRequest.account = result.account[index];
      }
      state.accounts = result.account;
      state.selectedAccounts.clear();
      state.dirty = false;
      $('accounts-dirty').textContent = '';
      syncAccountsDirtyBar();
      if (notifySuccess) {
        notify(t('accounts_saved_connection_settings_are_updating'), { kind: 'success', page: sourcePage });
      }
    } else {
      notify(t('previous_changes_were_saved_but_new_local_edits'), {
        kind: 'warning',
        page: sourcePage,
      });
    }
    renderAccounts();
    return current;
  } finally {
    if (auth === state.authGeneration) {
      setAccountOperation(false);
      flushAccountsReload();
    }
  }
}

function appendBounded(target, items) {
  target.push(...items);
  if (target.length > state.limit) target.splice(0, target.length - state.limit);
}

// 收包时立即更新有界缓冲和游标，只合并绘制。断开、重开或同步切换视图后旧帧不再写入。
function queueOutputRender(name, render) {
  const entry = state.streams.get(name);
  if (entry.outputFrame != null) return;
  entry.outputFrame = window.requestAnimationFrame(() => {
    entry.outputFrame = null;
    if (entry.closed) return;
    try {
      render(true);
    } catch (error) {
      notifyError(error);
    }
  });
}

function cancelOutputRender(name) {
  const entry = state.streams.get(name);
  if (entry?.outputFrame == null) return;
  window.cancelAnimationFrame(entry.outputFrame);
  entry.outputFrame = null;
}

function renderOutput(container, lines, follow, appendRows, keep, enterCount, logMode = false) {
  const removed = container.childElementCount - keep;
  const canGlide = logMode && follow && enterCount > 0;
  const restore = !follow && removed > 0;
  let scrollTop = canGlide || restore ? container.scrollTop : 0;
  const nearBottom = canGlide && container.scrollHeight - container.clientHeight - scrollTop <= 48;
  if (nearBottom && keep && removed) {
    // 满窗滚动时先扣除淘汰行的高度，否则等高行进出会让滑行动画失去位移。
    const droppedHeight = container.children[removed].offsetTop - container.firstElementChild.offsetTop;
    scrollTop = Math.max(0, scrollTop - droppedHeight);
  }
  const fragment = document.createDocumentFragment();
  appendRows(fragment, lines, keep, enterCount, logMode);
  if (keep) {
    // 与重绘时相同，只有本批新增行保留入场样式，避免动画填充状态随历史累积。
    const previous = logMode ? lastLogAnimMeta : lastTerminalAnimMeta;
    let node = container.lastElementChild;
    for (let i = 0; i < Math.min(keep, previous.enterCount); i += 1) {
      node.classList.remove('is-entering');
      node.style.animationDelay = '';
      node = node.previousElementSibling;
    }
    for (let i = 0; i < removed; i += 1) container.firstElementChild.remove();
    container.append(fragment);
  } else {
    container.replaceChildren(fragment);
  }
  if (!logMode) container.classList.toggle('output-bubbles', appendRows === appendTerminalBubbles);
  if (nearBottom) {
    const targetTop = Math.max(0, container.scrollHeight - container.clientHeight);
    glideScrollToBottom(container, scrollTop, targetTop);
  } else {
    if (logMode) cancelScrollGlide(container);
    if (follow) container.scrollTop = container.scrollHeight;
    else if (restore) container.scrollTop = scrollTop;
  }
}

let outputTimeLocale;
let outputTimeFormatter;
function outputTime(date) {
  if (!Number.isFinite(date.getTime())) return date.toString();
  const language = locale();
  if (language !== outputTimeLocale) {
    outputTimeFormatter = new Intl.DateTimeFormat(language, {
      year: 'numeric', month: 'numeric', day: 'numeric',
      hour: 'numeric', minute: 'numeric', second: 'numeric', hour12: false,
    });
    outputTimeLocale = language;
  }
  return outputTimeFormatter.format(date);
}

function appendTextRows(fragment, lines, start, enterCount, logMode) {
  const startEnter = lines.length - enterCount;
  for (let index = start; index < lines.length; index += 1) {
    const line = lines[index];
    let text = line.text ?? '';
    if (logMode) {
      const formatted = state.logMessageMode === 'cq' ? line.cq_text : line.op_text;
      text = formatted ?? text;
      const timestamp =
        typeof line.time === 'number'
          ? outputTime(new Date(line.time * 1000))
          : line.time || '';
      text = `${timestamp ? `[${timestamp}] ` : ''}[${levels[line.level] || 'INFO'}] ${text}`;
    } else if (line.name) {
      text = t('text_4', { 0: line.name, 1: text });
    }
    text = String(text).replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, '');
    const entering = index >= startEnter ? ' is-entering' : '';
    const node = rawElement('div', text, {
      class: `log-line ${logMode ? `level-${String(line.level).replace('-', 'n')}` : ''}${entering}`,
    });
    if (entering && enterCount > 1) node.style.animationDelay = `${(index - startEnter) * 16}ms`;
    fragment.append(node);
  }
}
const LOG_ANSI_ESCAPE = /\[[0-?]*[ -/]*[@-~]/g;

function stripAnsi(value) {
  return String(value).replace(LOG_ANSI_ESCAPE, '');
}

function logLineText(line) {
  const formatted = state.logMessageMode === 'cq' ? line.cq_text : line.op_text;
  return stripAnsi(formatted ?? line.text ?? '');
}

const LOG_SEPARATOR_PATTERN = /\s+-\s+/g;

function logTagLabel(segment) {
  const trimmed = segment.trim();
  const square = trimmed.match(/^\[([\s\S]*)\]$/);
  if (square) return { text: square[1].trim(), kind: 'bracket' };
  const angle = trimmed.match(/^<([\s\S]*)>$/);
  if (angle) return { text: angle[1].trim(), kind: 'angle' };
  return { text: trimmed, kind: 'plain' };
}

function splitPrefixedLog(text) {
  const value = String(text);
  const matches = [...value.matchAll(LOG_SEPARATOR_PATTERN)];
  const last = matches[matches.length - 1];
  if (!last || last.index <= 0) return null;
  const labels = value.slice(0, last.index).split(LOG_SEPARATOR_PATTERN)
    .map(logTagLabel).filter((label) => label.text);
  if (!labels.length) return null;
  return { labels, body: value.slice(last.index + last[0].length).trimStart() };
}

function logLineTime(line) {
  if (typeof line.time !== 'number') return {display: line.time || '', datetime: null};
  const date = new Date(line.time * 1000);
  if (!Number.isFinite(date.getTime())) return {display: '', datetime: null};
  return {
    display: outputTime(date),
    datetime: date.toISOString(),
  };
}

function appendLogCards(fragment, lines, start, enterCount) {
  const startEnter = lines.length - enterCount;
  for (let index = start; index < lines.length; index += 1) {
    const line = lines[index];
    const level = levels[line.level] || 'INFO';
    const levelKey = String(line.level ?? 2);
    const time = logLineTime(line);
    const text = logLineText(line);
    const prefixed = splitPrefixedLog(text);
    const entering = index >= startEnter;
    const card = rawElement('article', null, {
      class: entering ? 'log-card is-entering' : 'log-card',
      'data-level': levelKey,
    });
    if (entering && enterCount > 1) card.style.animationDelay = `${(index - startEnter) * 16}ms`;
    const meta = element('span', null, {class: 'log-card-meta'});
    meta.append(rawElement('span', level, {class: 'log-card-level'}));
    for (const label of prefixed?.labels || []) {
      meta.append(rawElement('span', label.text, {
        class: 'log-card-tag',
        'data-kind': label.kind,
      }));
    }
    card.append(meta);
    card.append(rawElement('pre', prefixed?.body ?? text, {class: 'log-card-message'}));
    const times = element('span', null, {class: 'log-card-times'});
    if (time.display) {
      const timeNode = rawElement('time', time.display, {class: 'log-card-time'});
      if (time.datetime) timeNode.setAttribute('datetime', time.datetime);
      times.append(timeNode);
    }
    if (times.childElementCount) card.append(times);
    fragment.append(card);
  }
}

function controlPressed(id) {
  const node = $(id);
  return Boolean(node && node.getAttribute('aria-pressed') === 'true');
}

function selectedLogLevels() {
  return [...document.querySelectorAll('#log-level-filter [data-log-level]:not([data-log-level="all"])')]
    .filter((button) => button.getAttribute('aria-pressed') === 'true')
    .map((button) => Number(button.dataset.logLevel));
}
function updateLogFilter() {
  const selected = selectedLogLevels();
  const allButton = document.querySelector('#log-level-filter [data-log-level="all"]');
  if (!allButton) return;
  const all = selected.length === Object.keys(levels).length;
  allButton.setAttribute('aria-pressed', String(all));
  allButton.dataset.partial = String(selected.length > 0 && !all);
}
function updateLogViewControl() {
  document.querySelectorAll('#log-view-switch [data-log-view]').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.logView === state.logViewMode));
  });
  syncSegmentedIndicator($('log-view-switch'));
}
function updateLogFormatControl() {
  const group = $('log-message-mode');
  if (!group) return;
  group.querySelectorAll('[data-log-format]').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.logFormat === state.logMessageMode));
  });
  syncSegmentedIndicator(group);
}
function setLogViewMode(mode) {
  state.logViewMode = mode === 'text' ? 'text' : 'cards';
  try {
    localStorage.setItem(logViewStorageKey, state.logViewMode);
  } catch {
    // 存储不可用时仅对当前页面生效。
  }
  updateLogViewControl();
  renderLogs();
}
function renderLogs(streaming = false) {
  if (!streaming) cancelOutputRender('logs');
  const output = $('log-output');
  const selected = streaming ? lastLogAnimMeta.selected : selectedLogLevels();
  const modeChanged = lastLogAnimMeta.initialized && (
    lastLogAnimMeta.viewMode !== state.logViewMode ||
    lastLogAnimMeta.format !== state.logMessageMode
  );
  // 只有流式更新会在原数组上裁头、追加。用行对象标识重叠区，不能用可能重复的消息内容。
  const tail = streaming && !modeChanged ? lastLogAnimMeta.tail : null;
  let lines = state.logs;
  let keep = tail ? lines.lastIndexOf(tail) + 1 : 0;
  const checkFrom = lastLogAnimMeta.allVisible ? keep : 0;
  for (let i = checkFrom; i < lines.length; i += 1) {
    if (selected.includes(lines[i].level)) continue;
    lines = lines.filter((line) => selected.includes(line.level));
    keep = tail ? lines.lastIndexOf(tail) + 1 : 0;
    break;
  }
  // 仅对流式新增的末尾最多 6 条做轻量入场，避免低端机在全量重绘时整屏重播。
  let enterCount = 0;
  if (lastLogAnimMeta.initialized && !modeChanged && lastLogAnimMeta.tailSeq !== null && lines.length) {
    let added = 0;
    for (let i = lines.length - 1; i >= 0; i -= 1) {
      if ((lines[i].sequence ?? -1) > lastLogAnimMeta.tailSeq) added += 1;
      else break;
    }
    if (added > 0 && added <= 6) enterCount = added;
  }
  const tailSeq = lines.length ? (lines[lines.length - 1].sequence ?? null) : null;
  const appendRows = state.logViewMode === 'text' ? appendTextRows : appendLogCards;
  renderOutput(output, lines, controlPressed('log-scroll'), appendRows, keep, enterCount, true);
  if (modeChanged || (!lastLogAnimMeta.initialized && lines.length > 0)) {
    restartMotionClass(output, 'is-view-switching', 180);
  }
  lastLogAnimMeta = {
    viewMode: state.logViewMode,
    format: state.logMessageMode,
    tailSeq,
    tail: lines[lines.length - 1],
    allVisible: lines === state.logs,
    selected,
    enterCount,
    initialized: lines.length > 0,
  };
  const count = $('log-count');
  const label = t('lines', { 0: lines.length, 1: state.limit });
  if (count.textContent !== label) count.textContent = label;
}
let logGeneration = 0;
async function loadLogDisplay() {
  const result = await api('/api/logs/display');
  const changed = state.logMessageMode !== result.format;
  state.logMessageMode = result.format;
  updateLogFormatControl();
  if (changed && state.page === 'logs') renderLogs();
}
async function openLogs() {
  const generation = ++logGeneration;
  closeStream('logs');
  state.logs = [];
  lastLogAnimMeta = { viewMode: state.logViewMode, format: state.logMessageMode, tailSeq: null, initialized: false };
  renderLogs();
  await loadLogDisplay();
  const selected = selectedLogLevels();
  if (!selected.length) return;
  // 全选等价于不过滤，后端约定用空 level 表示。
  const filter = selected.length === Object.keys(levels).length ? '' : selected.join(',');
  const query = `level=${encodeURIComponent(filter)}`;
  const result = await api(`/api/logs?${query}`);
  if (generation !== logGeneration || state.page !== 'logs') return;
  state.limit = result.limit;
  state.logs = result.items;
  renderLogs();
  let cursor = result.cursor;
  stream('logs', `/ws/logs?${query}&since=${result.cursor}`, (items) => {
    const fresh = items.filter((item) => item.sequence > cursor);
    if (!fresh.length) return;
    cursor = fresh[fresh.length - 1].sequence;
    appendBounded(state.logs, fresh);
    queueOutputRender('logs', renderLogs);
  });
}
function appendTerminalBubbles(fragment, lines, start, enterCount) {
  const selfId = ($('virtual-user')?.value || '').trim();
  const startEnter = lines.length - enterCount;
  for (let index = start; index < lines.length; index += 1) {
    const line = lines[index];
    const bubble = rawElement('article', null, {
      class: index >= startEnter ? 'output-bubble is-entering' : 'output-bubble',
    });
    if (selfId && line.user_id != null && String(line.user_id) === selfId) {
      bubble.classList.add('output-bubble-self');
    }
    const time = logLineTime(line);
    const text = stripAnsi(line.text ?? '');
    const prefixed = splitPrefixedLog(text);
    if (line.name || time.display || prefixed?.labels.length) {
      const head = element('header', null, {class: 'output-bubble-head'});
      if (line.name) head.append(rawElement('span', line.name, {class: 'output-bubble-name'}));
      for (const label of prefixed?.labels || []) {
        head.append(rawElement('span', label.text, {
          class: 'output-bubble-tag',
          'data-kind': label.kind,
        }));
      }
      if (time.display) {
        const timeNode = rawElement('time', time.display, {class: 'output-bubble-time'});
        if (time.datetime) timeNode.setAttribute('datetime', time.datetime);
        head.append(timeNode);
      }
      bubble.append(head);
    }
    bubble.append(rawElement('pre', prefixed?.body ?? text, {class: 'output-bubble-text'}));
    fragment.append(bubble);
  }
}
function appendOutputCards(fragment, lines, start, enterCount) {
  const startEnter = lines.length - enterCount;
  for (let index = start; index < lines.length; index += 1) {
    const line = lines[index];
    const card = rawElement('article', null, {
      class: index >= startEnter ? 'log-card output-card is-entering' : 'log-card output-card',
    });
    const time = logLineTime(line);
    const text = stripAnsi(line.text ?? '');
    const prefixed = splitPrefixedLog(text);
    const meta = element('span', null, {class: 'log-card-meta'});
    if (line.name) {
      meta.append(rawElement('span', line.name, {class: 'log-card-level'}));
    }
    for (const label of prefixed?.labels || []) {
      meta.append(rawElement('span', label.text, {
        class: 'log-card-tag',
        'data-kind': label.kind,
      }));
    }
    if (meta.childElementCount) card.append(meta);
    card.append(rawElement('pre', prefixed?.body ?? text, {class: 'log-card-message'}));
    const times = element('span', null, {class: 'log-card-times'});
    if (time.display) {
      const timeNode = rawElement('time', time.display, {class: 'log-card-time'});
      if (time.datetime) timeNode.setAttribute('datetime', time.datetime);
      times.append(timeNode);
    }
    if (times.childElementCount) card.append(times);
    fragment.append(card);
  }
}
function terminalLineSig(line) {
  if (!line) return '';
  return `${line.time ?? ''}|${line.user_id ?? ''}|${line.name ?? ''}|${String(line.text ?? '').slice(0, 64)}`;
}
function renderTerminalLogs(streaming = false) {
  if (!streaming) cancelOutputRender('terminal');
  const output = $('terminal-output');
  const follow = controlPressed('terminal-scroll');
  const conversation = terminalUsesConversation();
  const termKey = `${state.selected?.model || ''}:${state.selected?.hash || ''}`;
  const lines = state.terminalLogs;
  const sameStream = lastTerminalAnimMeta.initialized &&
    lastTerminalAnimMeta.key === termKey &&
    lastTerminalAnimMeta.viewMode === state.terminalViewMode;
  const modeChanged = lastTerminalAnimMeta.initialized &&
    lastTerminalAnimMeta.key === termKey &&
    lastTerminalAnimMeta.viewMode !== state.terminalViewMode;
  const keep = streaming && sameStream ? lines.lastIndexOf(lastTerminalAnimMeta.tail) + 1 : 0;
  let enterCount = 0;
  if (sameStream && lines.length > 0) {
    if (keep || lines.length > lastTerminalAnimMeta.lastLen) {
      const added = lines.length - (keep || lastTerminalAnimMeta.lastLen);
      if (added <= 6) enterCount = added;
    } else if (lastTerminalAnimMeta.lastSig && terminalLineSig(lines[lines.length - 1]) !== lastTerminalAnimMeta.lastSig) {
      for (let i = lines.length - 1; i >= Math.max(0, lines.length - 7); i -= 1) {
        if (terminalLineSig(lines[i]) === lastTerminalAnimMeta.lastSig) {
          const added = lines.length - 1 - i;
          if (added > 0 && added <= 6) enterCount = added;
          break;
        }
      }
    }
  }
  let appendRows = appendTextRows;
  if (conversation && state.terminalViewMode === 'bubbles') appendRows = appendTerminalBubbles;
  else if (!conversation && state.terminalViewMode === 'cards') appendRows = appendOutputCards;
  renderOutput(output, lines, follow, appendRows, keep, enterCount);
  if (modeChanged || (!lastTerminalAnimMeta.initialized && lines.length > 0)) {
    restartMotionClass(output, 'is-view-switching', 180);
  }
  lastTerminalAnimMeta = {
    key: termKey,
    viewMode: state.terminalViewMode,
    initialized: lines.length > 0,
    lastLen: lines.length,
    tail: lines[lines.length - 1],
    enterCount,
    lastSig: lines.length ? terminalLineSig(lines[lines.length - 1]) : '',
  };
  const count = $('terminal-count');
  const label = t('lines', { 0: lines.length, 1: state.limit });
  if (count.textContent !== label) count.textContent = label;
}
function updateTerminalViewControl() {
  const conversation = terminalUsesConversation();
  $('terminal-view-switch').hidden = !conversation;
  $('terminal-log-view-switch').hidden = conversation;
  document.querySelectorAll('[data-terminal-view]').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.terminalView === state.terminalViewMode));
  });
  $('terminal-count-wrap').hidden = conversation;
  syncSegmentedIndicator(conversation ? $('terminal-view-switch') : $('terminal-log-view-switch'));
}
function setTerminalViewMode(mode) {
  const allowed = terminalUsesConversation() ? ['bubbles', 'text'] : ['cards', 'text'];
  state.terminalViewMode = allowed.includes(mode) ? mode : allowed[0];
  try {
    localStorage.setItem(terminalViewStorageKey, state.terminalViewMode);
  } catch {
    // 存储不可用时仅对当前页面生效。
  }
  updateTerminalViewControl();
  renderTerminalLogs();
}
async function loadTerminals() {
  const previous = state.selected;
  const result = await api('/api/terminals');
  state.terminals = result.items;
  state.selected =
    state.terminals.find(
      (item) => item.hash === state.selected?.hash && item.model === state.selected?.model,
    ) ||
    state.terminals[0] ||
    null;
  renderTerminals();
  const switched =
    previous?.hash !== state.selected?.hash || previous?.model !== state.selected?.model;
  if (state.page === 'terminals' && state.selected && switched) openTerminal(state.selected);
}
function terminalLabel(terminal) {
  return `${t(terminalNames[terminal.model] || terminal.model)} · ${terminal.id}`;
}
let terminalDrawerReturnFocus = null;
let terminalDrawerTimer = 0;
function setTerminalDrawerOpen(open, { restoreFocus = true } = {}) {
  const drawer = $('terminal-drawer');
  const backdrop = $('terminal-drawer-backdrop');
  const picker = $('terminal-picker');
  if (!drawer || !backdrop || !picker) return;
  window.clearTimeout(terminalDrawerTimer);
  picker.setAttribute('aria-expanded', String(open));
  if (open) {
    terminalDrawerReturnFocus = document.activeElement;
    drawer.hidden = false;
    backdrop.hidden = false;
    window.requestAnimationFrame(() => {
      drawer.dataset.open = 'true';
      backdrop.dataset.open = 'true';
      const selected = drawer.querySelector('[aria-selected="true"]');
      (selected || drawer.querySelector('button'))?.focus({ preventScroll: true });
    });
  } else {
    drawer.dataset.open = 'false';
    backdrop.dataset.open = 'false';
    const ms = document.hidden ? 0 : motionMs(220);
    if (ms === 0) {
      drawer.hidden = true;
      backdrop.hidden = true;
    } else {
      terminalDrawerTimer = window.setTimeout(() => {
        if (drawer.dataset.open === 'true') return;
        drawer.hidden = true;
        backdrop.hidden = true;
      }, ms + 24);
    }
    if (restoreFocus) terminalDrawerReturnFocus?.focus?.({ preventScroll: true });
    terminalDrawerReturnFocus = null;
  }
}
function terminalDrawerFocusable() {
  const drawer = $('terminal-drawer');
  if (!drawer) return [];
  return [...drawer.querySelectorAll('button, [href], [tabindex]:not([tabindex="-1"])')]
    .filter((node) => !node.disabled && node.getClientRects().length > 0);
}
function trapTerminalDrawerFocus(event) {
  if (event.key !== 'Tab') return;
  const focusable = terminalDrawerFocusable();
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus({ preventScroll: true });
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus({ preventScroll: true });
  }
}
function renderTerminals() {
  const list = $('terminal-drawer-list');
  list.replaceChildren();
  for (const terminal of state.terminals) {
    const item = button(terminalLabel(terminal), () => {
      setTerminalDrawerOpen(false, { restoreFocus: false });
      openTerminal(terminal);
    });
    item.setAttribute('role', 'option');
    item.setAttribute('aria-selected', terminal === state.selected ? 'true' : 'false');
    list.append(item);
  }
  const selected = Boolean(state.selected);
  $('terminal-picker').hidden = !selected;
  $('terminal-picker-current').textContent = selected ? terminalLabel(state.selected) : '';
  $('terminal-empty').hidden = selected;
  $('terminal-content').hidden = !selected;
  if (!selected) {
    setTerminalDrawerOpen(false, { restoreFocus: false });
    closeStream('terminal');
  }
}
function updateTerminalOptions(terminal = state.selected) {
  const virtual = terminal?.model === 'virtual_terminal';
  closeDetailsSmooth($('terminal-options'), { immediate: true });
  $('virtual-options-fields').hidden = !virtual;
  $('terminal-options-empty').hidden = Boolean(virtual);
}
function openTerminal(terminal) {
  const switched = state.selected?.model !== terminal.model || state.selected?.hash !== terminal.hash;
  state.selected = terminal;
  rememberPage();
  state.terminalLogs = [];
  lastTerminalAnimMeta = {
    key: `${terminal.model}:${terminal.hash}`,
    viewMode: terminalViewModeFor(terminal),
    initialized: false,
    lastLen: 0,
    lastSig: '',
  };
  state.terminalViewMode = terminalViewModeFor(terminal);
  renderTerminals();
  updateTerminalViewControl();
  updateTerminalOptions(terminal);
  if (switched) restartMotionClass($('terminal-content'), 'is-view-switching', 180);
  $('terminal-output').replaceChildren();
  $('terminal-state').textContent = t('connecting');
  $('terminal-qr-wrap').hidden = !(terminal.qrcode || terminal.qrcode_url);
  stream(
    'terminal',
    `/ws/terminal/${encodeURIComponent(terminal.model)}/${encodeURIComponent(terminal.hash)}`,
    (items, history) => {
      if (history) state.terminalLogs = [];
      appendBounded(state.terminalLogs, items);
      queueOutputRender('terminal', renderTerminalLogs);
    },
    (text) => {
      $('terminal-state').textContent = text;
    },
  );
}
const qrBindPath = '/api/accounts/qqguild/qr-bind';
const qrBindOrigin = 'https://q.qq.com';

function prefersQQJumpLogin() {
  return /Android|iPhone|iPod|Mobile/i.test(navigator.userAgent) ||
    Boolean(window.matchMedia?.('(pointer: coarse) and (max-width: 56rem)').matches);
}

function buildQQForwardUrl(qrUrl) {
  if (typeof qrUrl !== 'string') return '';
  qrUrl = qrUrl.trim();
  if (!safeURL(qrUrl, qrBindOrigin)) return '';
  let binary = '';
  for (const byte of new TextEncoder().encode(qrUrl)) binary += String.fromCharCode(byte);
  const base64Url = btoa(binary);
  const inner = `src_type=web&version=1&url_prefix=${base64Url}&t=${Date.now()}`;
  return `mqqapi://forward/url?${encodeURIComponent(inner)}&plg_auth=1`;
}

function deleteQrBind(path, token) {
  // 卸载时仍发出 DELETE；过期登录的清理响应不应打断新登录。
  return fetch(path, { method: 'DELETE', headers: { 'X-Auth-Token': token }, keepalive: true })
    .catch(() => {});
}

function releaseQRCode() {
  const qr = state.qr;
  if (!qr) return;
  state.qr = null;
  clearTimeout(qr.timer);
  qr.controller.abort();
  qr.pendingCredentials = null;
  if (qr.resolveConfirm) {
    const resolve = qr.resolveConfirm;
    qr.resolveConfirm = null;
    resolve(false);
  }
  const removal = qr.path ? deleteQrBind(qr.path, qr.token) : null;
  if (qr.imageURL) URL.revokeObjectURL(qr.imageURL);
  $('qr-image').hidden = $('qr-link').hidden = true;
  $('qr-image').removeAttribute('src');
  $('qr-link').removeAttribute('href');
  $('qr-jump').hidden = true;
  $('qr-qq-jump').removeAttribute('href');
  $('qr-confirm').hidden = true;
  $('qr-confirm-message').textContent = '';
  $('qr-code').hidden = false;
  $('qr-toggle-code').setAttribute('aria-expanded', 'false');
  $('qr-toggle-code').textContent = t('use_qr_code_instead');
  return removal;
}

function closeQRCode() {
  const removal = releaseQRCode();
  if ($('qr-dialog').open) $('qr-dialog').close();
  return removal;
}

function openQRCode(title, apply = null) {
  releaseQRCode();
  const qr = { apply, token: state.token, controller: new AbortController() };
  state.qr = qr;
  $('qr-title').textContent = title;
  $('qr-image').hidden = $('qr-link').hidden = true;
  $('qr-status').hidden = $('qr-actions').hidden = !apply;
  $('qr-status').textContent = apply
    ? t(prefersQQJumpLogin() ? 'preparing_qq_sign_in' : 'getting_qr_code')
    : '';
  openDialogSmooth($('qr-dialog'));
  return qr;
}

function qrIsOpen(qr) {
  return state.qr === qr && $('qr-dialog').open;
}

async function loadQRImage(qr, path) {
  const response = await fetch(path, {
    headers: { 'X-Auth-Token': qr.token }, signal: qr.controller.signal, cache: 'no-store',
  });
  if (!response.ok) throw new Error(t('the_qr_code_is_invalid_or_unreadable'));
  const blob = await response.blob();
  if (!qrIsOpen(qr)) return;
  qr.imageURL = URL.createObjectURL(blob);
  $('qr-image').src = qr.imageURL;
  $('qr-image').hidden = false;
}

function setQRLink(url, origin = null) {
  if (!safeURL(url, origin)) return;
  $('qr-link').href = url;
  $('qr-link').hidden = false;
}

async function showQRCode(terminal) {
  // 终端推送不能取代用户正在确认的官方绑定。
  if (state.qr?.apply && qrIsOpen(state.qr)) return;
  const qr = openQRCode(t('scan_with_account', { 0: terminal.id || terminal.hash }));
  setQRLink(terminal.qrcode_url);
  if (!terminal.qrcode) return;
  try {
    await loadQRImage(qr, `/api/terminal/${encodeURIComponent(terminal.model)}/${encodeURIComponent(terminal.hash)}/qrcode`);
  } catch (error) {
    if (qrIsOpen(qr)) {
      $('qr-status').hidden = false;
      $('qr-status').textContent = error.message;
    }
  }
}

function showQrBindError(qr, message) {
  if (!qrIsOpen(qr)) return;
  // 停止旧会话并清除失效链接，保留原入口供刷新重试。
  openQRCode($('qr-title').textContent, qr.apply);
  $('qr-status').textContent = message;
}

async function toggleQrBindCode() {
  const qr = state.qr;
  if (!qr?.apply || !qrIsOpen(qr) || $('qr-jump').hidden) return;
  const expanded = $('qr-code').hidden;
  $('qr-code').hidden = !expanded;
  $('qr-toggle-code').setAttribute('aria-expanded', String(expanded));
  $('qr-toggle-code').textContent = t(expanded ? 'hide_qr_code' : 'use_qr_code_instead');
  if (!expanded || qr.imageURL || qr.loadingImage) return;
  qr.loadingImage = true;
  $('qr-status').textContent = t('loading_qr_code');
  try {
    await loadQRImage(qr, `${qr.path}/qrcode`);
    if (qrIsOpen(qr)) $('qr-status').textContent = qr.waitMessage;
  } catch (error) {
    if (qr.controller.signal.aborted || !qrIsOpen(qr)) return;
    // 手机切去 QQ 期间浏览器挂起可能中断在途轮询；保留会话待切回或下次定时重试。
    if (!error.status && (document.hidden || qr.sawHidden || qr.repollOnSettle)) return;
    showQrBindError(qr, error.message);
  } finally {
    qr.loadingImage = false;
  }
}

function confirmQrDuplicate(qr, appId) {
  if (!qrIsOpen(qr)) return Promise.resolve(false);
  $('qr-jump').hidden = true;
  $('qr-code').hidden = true;
  $('qr-status').hidden = true;
  $('qr-actions').hidden = true;
  $('qr-confirm-message').textContent = t('account_already_exists_update_only_the', { 0: appId });
  $('qr-confirm').hidden = false;
  $('qr-confirm-accept').focus();
  return new Promise((resolve) => {
    qr.resolveConfirm = (accepted) => {
      qr.resolveConfirm = null;
      $('qr-confirm').hidden = true;
      $('qr-confirm-message').textContent = '';
      resolve(accepted);
    };
  });
}

async function finishQrBind(qr, credentials) {
  if (!qrIsOpen(qr)) return;
  clearTimeout(qr.timer);
  qr.timer = null;
  if (qr.jumpMode && qr.apply === createScannedAccount) {
    // 移动端在页面内确认重复账号覆盖，避免浏览器静默拦截切回前台时的 window.confirm。
    qr.path = '';
    try {
      await qr.apply(credentials, {
        confirmDuplicate: (appId) => confirmQrDuplicate(qr, appId),
        beforeSave: () => {
          if (state.qr === qr) closeQRCode();
        },
      });
    } catch (error) {
      notifyError(error);
    } finally {
      if (state.qr === qr) closeQRCode();
    }
    return;
  }
  closeQRCode();
  try {
    await qr.apply(credentials);
  } catch (error) {
    notifyError(error);
  }
}

function scheduleQrBindPoll(qr) {
  if (!qrIsOpen(qr) || qr.polling || qr.timer || qr.pendingCredentials) return;
  qr.timer = setTimeout(() => pollQrBind(qr), qr.interval);
}

async function pollQrBind(qr) {
  if (!qrIsOpen(qr) || !qr.path || qr.polling || qr.pendingCredentials || qr.controller.signal.aborted) return;
  clearTimeout(qr.timer);
  qr.timer = null;
  qr.polling = true;
  try {
    const result = await api(qr.path, { signal: qr.controller.signal });
    if (!qrIsOpen(qr)) return;
    if (result.status === 2) {
      const credentials = Array.isArray(result.credentials)
        ? result.credentials.filter((item) => item?.app_id && item?.app_secret)
        : [];
      if (!credentials.length) throw new Error(t('no_bot_credentials_received_refresh_the_qr_code'));
      if (document.hidden) {
        qr.pendingCredentials = credentials;
        $('qr-status').textContent = t('qq_authorization_confirmed_return_to_this_page');
        return;
      }
      await finishQrBind(qr, credentials);
    } else if (result.status === 0 || result.status === 1) {
      if (!qr.loadingImage) $('qr-status').textContent = qr.waitMessage;
    } else {
      showQrBindError(qr, t('the_qr_code_has_expired_refresh_it'));
    }
  } catch (error) {
    if (qr.controller.signal.aborted || !qrIsOpen(qr)) return;
    // 手机切去 QQ 期间浏览器挂起可能中断在途轮询；保留会话待切回或下次定时重试。
    if (!error.status && (document.hidden || qr.sawHidden || qr.repollOnSettle)) return;
    showQrBindError(qr, error.message);
  } finally {
    qr.polling = false;
    if (qr.pendingCredentials) {
      if (!document.hidden && qrIsOpen(qr)) {
        const pending = qr.pendingCredentials;
        qr.pendingCredentials = null;
        await finishQrBind(qr, pending);
      }
    } else if (qr.repollOnSettle && qrIsOpen(qr)) {
      qr.repollOnSettle = false;
      pollQrBind(qr);
    } else {
      scheduleQrBindPoll(qr);
    }
  }
}

async function startQrBind(apply) {
  const qr = openQRCode(t(apply === createScannedAccount ? 'create_with_qq_official_qr_code' : 'fill_with_qq_official_qr_code'), apply);
  const pathFor = (result) => `${qrBindPath}/${encodeURIComponent(result.bind_id)}`;
  try {
    // 不中断建单：即便用户已取消，也必须接收迟到的 bind_id 并释放服务端会话。
    const result = await api(qrBindPath, { method: 'POST' }, (late) => deleteQrBind(pathFor(late), qr.token));
    if (!qrIsOpen(qr)) return deleteQrBind(pathFor(result), qr.token);
    qr.interval = result.poll_interval * 1000;
    qr.path = pathFor(result);
    const jumpUrl = prefersQQJumpLogin() && buildQQForwardUrl(result.qr_url);
    qr.jumpMode = Boolean(jumpUrl);
    qr.waitMessage = t(jumpUrl ? 'confirm_the_binding_in_qq' : 'scan_with_mobile_qq_and_confirm_the_binding');
    setQRLink(result.qr_url, qrBindOrigin);
    if (jumpUrl) {
      $('qr-code').hidden = true;
      $('qr-qq-jump').href = jumpUrl;
      $('qr-jump').hidden = false;
    } else {
      await loadQRImage(qr, `${qr.path}/qrcode`);
    }
    if (!qrIsOpen(qr)) return;
    $('qr-status').textContent = qr.waitMessage;
    scheduleQrBindPoll(qr);
  } catch (error) {
    showQrBindError(qr, error.message);
  }
}

function safeURL(value, origin = null) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password &&
      (!origin || url.origin === origin);
  } catch {
    return false;
  }
}
async function loadPlugins() {
  const generation = ++state.pluginListGeneration;
  const result = await api('/api/plugins');
  if (generation !== state.pluginListGeneration) return result;
  const plugins = result.shallow_plugin_data_dict || {};
  // 重载未完成时宿主可能仍是旧列表；不要把已经收起的菜单和页面刷回来。
  if (state.pluginReload && Object.keys(plugins).length) return result;
  state.plugins = plugins;
  state.pluginOrder = result.shallow_plugin_order_list || [];
  state.pluginPriority = result.shallow_plugin_priority_dict || {};
  state.priorityRevision = result.revision || '';
  state.priorityError = result.priority_error || '';
  state.pages = result.shallow_plugin_webui_list || [];
  renderPlugins();
  renderPluginNavigation();
  updateBackToTop();
  return result;
}
async function loadPluginAccounts() {
  const generation = ++state.pluginAccountsGeneration;
  const authGeneration = state.authGeneration;
  try {
    const result = await api('/api/plugins/accounts');
    if (generation !== state.pluginAccountsGeneration || authGeneration !== state.authGeneration || !state.token) {
      return null;
    }
    state.pluginAccounts = result.plugins || {};
    state.pluginAccountsList = Array.isArray(result.accounts) ? result.accounts : [];
    state.pluginAccountsRevision = result.revision || '';
    state.pluginAccountsError = result.accounts_error || '';
    renderPlugins();
    return result;
  } catch (error) {
    if (error.authHandled || error.authObsolete) throw error;
    if (generation === state.pluginAccountsGeneration && authGeneration === state.authGeneration && state.token) {
      state.pluginAccountsError = error.message || String(error);
      renderPlugins();
    }
    return null;
  }
}
function newOpkDraft() {
  return {
    inventory: null, request: 0, loadError: '', filter: '*', search: '', selected: new Set(),
    uploads: new Map(), deletes: new Set(), feedback: [], errors: [], itemErrors: {},
    marketChecks: {}, plan: null, busy: false,
  };
}

function opkDir(path) {
  return path ? `plugin/app/${path}` : t('plugin_app_root');
}

function opkVersion(item) {
  return `${item.version ?? '—'} / ${item.svn ?? '—'}`;
}

function opkMessages(messages, className = '') {
  const list = element('ul', null, { class: `opk-messages ${className}` });
  for (const message of messages) list.append(rawElement('li', message));
  return list;
}

function opkUploadsMatch(body, uploads) {
  return body.uploads.length === uploads.size && body.uploads.every((item) => uploads.has(item.upload_id));
}

async function loadOpkFiles() {
  const draft = state.opk;
  const request = ++draft.request;
  try {
    const inventory = await api('/api/plugins/files');
    if (draft !== state.opk || request !== draft.request) return false;
    draft.inventory = inventory;
    draft.loadError = '';
    const uploads = new Map();
    for (const summary of inventory.staged) {
      const existing = draft.uploads.get(summary.upload_id);
      uploads.set(summary.upload_id, existing ? { ...existing, summary } : { summary, target: summary.target_dir });
    }
    if (draft.plan && (draft.plan.body.revision !== inventory.revision || !opkUploadsMatch(draft.plan.body, uploads))) {
      invalidateOpkPlan(draft);
      draft.errors = [t('the_plugin_file_list_changed_revalidate_and')];
    }
    draft.uploads = uploads;
    const live = new Set(inventory.opks.map((item) => item.path));
    draft.selected = new Set([...draft.selected].filter((path) => live.has(path)));
    if (draft.filter !== '*' && draft.filter !== '' && !inventory.folders.some((dir) => dir.path === draft.filter)) {
      draft.filter = '*';
    }
    return true;
  } catch (error) {
    if (draft === state.opk && request === draft.request && !error.authHandled && !error.authObsolete) {
      draft.loadError = t('unable_to_read_plugin_files', { 0: error.message });
    }
    return false;
  } finally {
    if (draft === state.opk && request === draft.request) {
      renderOpkFiles();
      renderOpkBatch();
      if (state.page === 'plugins' && state.market.catalog) renderMarketPage();
    }
  }
}

function opkSourceDirs(inventory) {
  return new Set((inventory?.source_plugins || []).map((item) => item.path));
}

function opkFolderOptions(select, target, inventory, filter) {
  const sources = opkSourceDirs(inventory);
  const operable = [...new Set(['', ...(inventory?.folders || []).map((folder) => folder.path)])]
    .filter((path) => !sources.has(path));
  const paths = new Set([...operable, ...sources]);
  if (filter) select.append(element('option', 'all_directories', { value: '*' }));
  if (target !== '*' && !paths.has(target)) {
    select.append(element('option', t('directory_unavailable', { 0: opkDir(target) }), { value: target, disabled: '' }));
  }
  for (const path of paths) {
    const source = sources.has(path);
    const label = opkDir(path) + (source ? t('source_directory_read_only') : '');
    const option = rawElement('option', label, { value: path });
    option.disabled = source;
    select.append(option);
  }
  select.value = target;
}

function renderOpkDuplicates(groups) {
  $('plugin-file-duplicates').hidden = !groups.length;
  const container = $('opk-duplicate-groups');
  container.replaceChildren();
  for (const group of groups) {
    const section = element('div', null, { class: 'opk-duplicate-group' });
    section.append(rawElement('strong', group.namespaces.join(' / ')));
    if (group.has_case_conflict) section.append(' ', element('span', 'namespace_case_conflict'));
    for (const item of group.items) {
      const line = element('div', null, { class: 'opk-duplicate-entry' });
      line.append(rawElement('code', item.path, { class: 'opk-file-path' }),
        element('span', item.is_opk ? 'OPK' : 'source_plugin', { class: item.is_opk ? 'opk-badge' : 'opk-badge muted' }),
        rawElement('span', `${item.namespace} / ${opkVersion(item)}`));
      if (item.loaded || item.path === group.active_path) {
        line.append(element('span', 'currently_loading', { class: 'opk-badge' }));
      }
      const others = group.items.filter((entry) => entry.is_opk && entry.path !== item.path);
      if (others.length) {
        const keep = button('keep_this_copy', () => {
          if (state.opk.busy) return;
          state.opk.deletes.delete(item.path);
          queueOpkDeletes(others.map((entry) => entry.path));
          return openOpkBatch();
        });
        keep.setAttribute('aria-label', t('keep_this_copy_2', { 0: item.path }));
        line.append(keep);
      }
      section.append(line);
    }
    container.append(section);
  }
}

function opkSearchTerms() {
  return (state.opk.search || '').toLowerCase().split(/\s+/).filter(Boolean);
}

function opkMatchesTerms(values, terms) {
  if (!terms.length) return true;
  const haystack = values.join(' ').toLowerCase();
  return terms.every((term) => haystack.includes(term));
}

function filteredOpkFiles() {
  const draft = state.opk;
  const terms = opkSearchTerms();
  return (draft.inventory?.opks || []).filter((item) => (
    (draft.filter === '*' || item.parent_dir === draft.filter) &&
    opkMatchesTerms([item.name, item.filename, item.path, item.namespace], terms)
  ));
}

function selectedOpks() {
  const draft = state.opk;
  return filteredOpkFiles().filter((item) => draft.selected.has(item.path) && !draft.deletes.has(item.path));
}

function renderOpkSelection() {
  const draft = state.opk;
  const selectable = filteredOpkFiles().filter((item) => !draft.deletes.has(item.path));
  const count = selectable.filter((item) => draft.selected.has(item.path)).length;
  const all = $('plugin-files-select-all');
  if (all) {
    all.disabled = !selectable.length || draft.busy;
    all.checked = count > 0 && count === selectable.length;
    all.indeterminate = count > 0 && !all.checked;
  }
  $('plugin-files-delete-selected').disabled = !count || draft.busy;
  $('plugin-files-delete-selected').textContent = count
    ? t('delete_selected_opk_2', { 0: count })
    : t('delete_selected_opk');
}

function toggleOpkSearch(open) {
  const search = $('plugin-files-search');
  if (!search) return;
  $('plugin-files-search-toggle')?.setAttribute('aria-expanded', String(open));
  if (open) {
    showWithMotion(search, { durationMs: 200 });
    search.focus({ preventScroll: true });
  } else {
    search.value = state.opk.search = '';
    hideWithMotion(search, { durationMs: 140 });
  }
}

function updateOpkFilesBadge() {
  const badge = $('plugin-files-badge');
  if (!badge) return;
  const draft = state.opk;
  const pendingCount = draft.uploads.size + draft.deletes.size;
  const duplicateCount = (draft.inventory?.duplicates || []).length;
  const count = pendingCount > 0 ? pendingCount : duplicateCount;
  updateAnimatedBadge(badge, count > 0 ? String(count) : '', count > 0);
}

function renderOpkFiles() {
  const draft = state.opk;
  const inventory = draft.inventory;
  $('plugin-files-pending').hidden = !inventory?.reload_required;
  $('plugin-files-review').textContent = t('review_pending_changes', {
    0: draft.uploads.size + draft.deletes.size,
  });
  if ($('market-review-draft')) {
    $('market-review-draft').textContent = t('review_pending_changes', {
      0: draft.uploads.size + draft.deletes.size,
    });
  }
  if (state.market?.initialized) renderMarketPage();
  updateOpkFilesBadge();
  renderOpkDuplicates(inventory?.duplicates || []);
  const filter = $('plugin-files-filter');
  filter.replaceChildren();
  opkFolderOptions(filter, draft.filter, inventory, true);
  filter.disabled = !inventory;
  const terms = opkSearchTerms();
  const sources = $('plugin-files-sources');
  sources.replaceChildren();
  const sourceList = (inventory?.source_plugins || []).filter((source) => (
    (draft.filter === '*' || source.parent_dir === draft.filter) &&
    opkMatchesTerms([source.path, source.name, source.namespace], terms)
  ));
  if (sourceList.length) {
    const head = element('div', null, { class: 'opk-sources-head' });
    head.append(
      rawElement('strong', `${t('source_plugin')} (${sourceList.length})`),
      element('span', t('cannot_be_uploaded_here_or_deleted_through_webui'), { class: 'opk-sources-hint' }),
    );
    const list = element('div', null, { class: 'opk-source-list' });
    for (const source of sourceList) {
      const entry = element('div', null, { class: 'opk-source', title: source.path });
      entry.append(rawElement('code', source.path));
      list.append(entry);
    }
    sources.append(head, list);
  }
  sources.hidden = !sources.childElementCount;
  const rows = $('plugin-file-rows');
  rows.replaceChildren();
  const files = filteredOpkFiles();
  $('plugin-files-table').hidden = !files.length;
  $('plugin-files-status').textContent = draft.loadError || (!inventory ? t('reading_plugin_files') :
    files.length ? t('opk_files', { 0: files.length }) :
      t(terms.length ? 'no_matching_plugins' : 'there_are_no_opk_files_here'));
  for (const item of files) {
    const card = element('article', null, { class: 'opk-file-card', role: 'listitem' });
    const queued = draft.deletes.has(item.path);
    card.dataset.queued = queued ? 'true' : 'false';
    const head = element('div', null, { class: 'opk-file-card-head' });
    const select = element('input', null, {
      type: 'checkbox',
      class: 'opk-file-select',
      'aria-label': t('select_2', { 0: item.path }),
    });
    select.disabled = queued || draft.busy;
    select.checked = !queued && draft.selected.has(item.path);
    if (select.checked) card.classList.add('is-selected');
    select.onchange = () => {
      if (select.checked) draft.selected.add(item.path);
      else draft.selected.delete(item.path);
      card.classList.toggle('is-selected', select.checked);
      renderOpkSelection();
    };
    const identity = element('div', null, { class: 'opk-file-card-identity' });
    identity.append(
      rawElement('div', item.name || item.filename || '—', { class: 'opk-file-card-name' }),
      rawElement('code', item.path, { class: 'opk-file-path' }),
    );
    head.append(select, identity);

    const regions = element('div', null, { class: 'card-regions opk-file-regions' });
    regions.append(
      cardRegion('namespace', item.namespace || '—', 'mono'),
      cardRegion('version_svn', opkVersion(item), 'mono'),
    );

    const status = element('div', null, { class: 'opk-file-status' });
    const states = [item.loaded ? t('currently_loaded') : t('not_loaded')];
    if (queued) states.push(t('pending_deletion'));
    if (item.nested) states.push(t(item.nested === 'opk' ? 'nested_opk' : 'directory_nesting'));
    if (item.bom_error) states.push(t('app_json_has_a_utf_8_bom'));
    if (item.parse_error) states.push(t('parse_failed', { 0: item.parse_error }));
    for (const label of states) status.append(rawElement('span', label, { class: 'opk-badge' }));

    const actions = element('div', null, { class: 'actions opk-file-card-actions' });
    const remove = button('add_to_deletion_draft', () => queueOpkDeletes([item.path]));
    remove.disabled = queued || draft.busy;
    actions.append(remove);

    const footer = element('div', null, { class: 'opk-file-card-footer' });
    footer.append(status, actions);
    card.append(head, regions, footer);
    rows.append(card);
  }
  renderOpkSelection();
}

function invalidateOpkPlan(draft) {
  draft.plan = null;
  draft.errors = [];
  draft.itemErrors = {};
  draft.marketChecks = {};
}

function queueOpkDeletes(paths) {
  const draft = state.opk;
  if (draft.busy) return;
  for (const path of paths) {
    draft.deletes.add(path);
    draft.selected.delete(path);
  }
  invalidateOpkPlan(draft);
  renderOpkFiles();
  renderOpkBatch();
}

function opkPreset(draft) {
  return draft.filter === '*' ? '' : draft.filter;
}

function opkPlacements(item, inventory) {
  const summary = item.summary;
  const namespace = summary.namespace;
  const existing = (inventory ? inventory.opks : summary.existing_opks).filter((opk) => namespace &&
    opk.namespace === namespace);
  const directories = [...new Set([item.target, ...existing.map((opk) => opk.parent_dir)])];
  return { existing, directories };
}

function opkLivePlacementErrors(item, inventory) {
  const { summary } = item;
  if (!inventory) return item.target === summary.target_dir ? summary.errors : summary.validation_errors || [];
  const errors = [...(summary.validation_errors || [])];
  const folders = new Set((inventory.folders || []).map((dir) => dir.path));
  if (!folders.has(item.target)) {
    errors.push(t('the_upload_target_must_be_an_existing_category'));
  }
  const namespace = summary.namespace;
  if (!namespace) return errors;
  const folded = namespace.toLowerCase();
  const targetName = `${namespace}.opk`.toLowerCase();
  for (const source of inventory.source_plugins || []) {
    const path = source.path || 'plugin/app';
    if (source.namespace?.toLowerCase() === folded && source.namespace !== namespace) {
      errors.push(t('conflicts_with_existing_plugin_case', {
        0: namespace, 1: source.namespace, 2: path,
      }));
    }
    if (source.namespace === namespace) {
      errors.push(t('a_source_plugin_with_the_same_namespace_already', { 0: path }));
    }
  }
  for (const opk of inventory.opks || []) {
    const stem = opk.filename ? opk.filename.slice(0, -4) : '';
    const clashes = [opk.namespace, stem].filter((name) => name && name.toLowerCase() === folded && name !== namespace);
    if (clashes.length) {
      errors.push(t('conflicts_with_existing_plugin_case', {
        0: namespace, 1: [...new Set(clashes)].join(' / '), 2: opk.path,
      }));
    } else if (opk.namespace !== namespace && opk.parent_dir === item.target && opk.filename?.toLowerCase() === targetName) {
      errors.push(t('the_destination_is_occupied_by_an_opk_with_a', {
        0: opk.path, 1: opk.namespace,
      }));
    }
  }
  return errors;
}

function editOpkItem(draft, card, control, change) {
  change();
  invalidateOpkPlan(draft);
  const controls = 'select, input, button';
  const position = [...card.querySelectorAll(controls)].indexOf(control);
  renderOpkBatch();
  document.getElementById(card.id)?.querySelectorAll(controls)[position]?.focus({ preventScroll: true });
}

function renderOpkUpload(item, draft, index) {
  const { summary } = item;
  const card = element('section', null, { class: 'opk-card opk-batch-card is-upload', id: `opk-upload-${index}` });
  const errors = [...new Set([...opkLivePlacementErrors(item, draft.inventory),
    ...(draft.itemErrors[summary.upload_id] || [])])];
  const { existing, directories } = opkPlacements(item, draft.inventory);
  if (errors.length) card.classList.add('has-errors');

  const head = element('div', null, { class: 'opk-batch-card-head' });
  const titleWrap = element('div', null, { class: 'opk-batch-card-title' });
  titleWrap.append(rawElement('h3', summary.name || summary.filename));
  const badges = element('div', null, { class: 'opk-batch-badges' });
  badges.append(element('span', summary.source === 'market' ? 'opk_source_market' : 'opk_source_local', {
    class: `market-flag ${summary.source === 'market' ? 'is-accent' : ''}`,
  }));
  if (errors.length) {
    badges.append(element('span', 'opk_status_has_errors', { class: 'market-flag is-danger' }));
  } else if (summary.binary_warnings.length) {
    badges.append(element('span', 'opk_status_has_binaries', { class: 'market-flag is-warning' }));
  } else if (existing.length) {
    badges.append(element('span', 'opk_status_will_overwrite', { class: 'market-flag is-accent' }));
  } else {
    badges.append(element('span', 'opk_status_ready', { class: 'market-flag is-success' }));
  }
  titleWrap.append(badges);

  const cancel = button('cancel_upload', () => discardOpkUploads(summary.upload_id), 'opk-batch-card-remove');
  cancel.disabled = draft.busy;
  head.append(titleWrap, cancel);
  card.append(head);

  const meta = element('div', null, { class: 'opk-batch-meta' });
  meta.append(
    rawElement('span', summary.filename, { class: 'opk-batch-meta-chip mono' }),
    rawElement('span', summary.namespace || '—', { class: 'opk-batch-meta-chip mono' }),
    rawElement('span', opkVersion(summary), { class: 'opk-batch-meta-chip mono' }),
    rawElement('span', `${t('opk_target_dir_label')}: ${opkDir(item.target)}`, { class: 'opk-batch-meta-chip' }),
  );
  card.append(meta);

  if (summary.nested) {
    card.append(element('p',
      t('rebuilt_as_a_standard_opk_on_submit', {
        0: t(summary.nested === 'opk' ? 'nested_opk' : 'directory_nesting'),
      }),
      { class: 'opk-batch-note' }));
  }
  if (summary.bom_error) {
    card.append(element('p', 'app_json_has_a_utf_8_bom_re_upload_it_as_utf_8', { class: 'opk-errors opk-batch-note' }));
  }
  if (summary.warnings.length) card.append(opkMessages(summary.warnings));
  if (errors.length) card.append(opkMessages(errors, 'opk-errors'));

  const mCheck = draft.marketChecks?.[summary.upload_id];
  const fixableDeps = mCheck
    ? [...(mCheck.missing_plugins || []), ...(mCheck.outdated_plugins || [])]
      .map((dep) => dep?.namespace)
      .filter((ns) => ns && findMarketPluginByNamespace(ns))
    : [];
  if (mCheck?.warnings?.length) card.append(opkMessages(mCheck.warnings));

  const controlsRow = element('div', null, { class: 'opk-batch-controls' });
  const label = element('label', 'upload_directory', { class: 'opk-batch-dir-field' });
  const target = element('select');
  opkFolderOptions(target, item.target, draft.inventory, false);
  target.disabled = draft.busy;
  target.onchange = () => editOpkItem(draft, card, target, () => {
    item.target = target.value;
    item.keep = undefined;
  });
  label.append(target);
  enhanceSelect(target);
  controlsRow.append(label);
  if (fixableDeps.length) {
    const fixBtn = button('market_install_missing_deps_one_click', async () => {
      $('plugin-batch-dialog')?.close();
      await installMarketNamespaces(fixableDeps, summary.market_meta?.source_id || '');
    }, 'primary');
    fixBtn.disabled = draft.busy;
    controlsRow.append(fixBtn);
  }
  card.append(controlsRow);

  if (!errors.length && directories.length > 1) {
    // 默认选覆盖已有同名 OPK 的目录；都不覆盖时取第一项。
    // 与后端 str.casefold() 对齐（ß/SS 等），否则 Unicode 同名时会选错目录。
    const fold = (value) => String(value).toUpperCase().toLowerCase();
    const destPathFor = (dir) => (dir ? `${dir}/${summary.namespace}.opk` : `${summary.namespace}.opk`);
    const overwritingDir = directories.find((dir) => existing.some((opk) =>
      opk.parent_dir === dir && fold(opk.path) === fold(destPathFor(dir))));
    if (!directories.includes(item.keep)) item.keep = overwritingDir ?? directories[0];
    const choices = element('fieldset', null, { class: 'opk-batch-placements' });
    choices.disabled = draft.busy;
    choices.append(element('legend', 'this_plugin_is_already_installed_choose_the'));
    for (const dir of directories) {
      const choice = element('label', null, { class: 'check' });
      const radio = element('input', null, { type: 'radio', name: `opk-keep-${index}`, value: dir });
      radio.checked = item.keep === dir;
      const destPath = destPathFor(dir);
      const overwrites = existing.filter((opk) => opk.parent_dir === dir &&
        fold(opk.path) === fold(destPath)).map((opk) => opk.path);
      const deletes = existing.filter((opk) => !overwrites.includes(opk.path)).map((opk) => opk.path);
      const effect = [opkDir(dir), ...overwrites.map((path) => t('overwrite_2', { 0: path })),
        ...deletes.map((path) => t('delete_3', { 0: path }))];
      radio.onchange = () => editOpkItem(draft, card, radio, () => {
        item.keep = dir;
      });
      choice.append(radio, rawElement('span', effect.join(' / ')));
      choices.append(choice);
    }
    card.append(choices);
  } else if (!errors.length && existing.length) {
    const destPath = item.target ? `${item.target}/${summary.namespace}.opk` : `${summary.namespace}.opk`;
    for (const opk of existing) {
      const verb = opk.path.toLowerCase() === destPath.toLowerCase() ? 'will_overwrite' : 'will_delete_the_old_copy_in_the_same_namespace';
      card.append(element('p', `${t(verb)} ${opk.path}${t('text_6', { 0: opkVersion(opk) })}`, {
        class: 'opk-batch-note is-accent',
      }));
    }
  }
  if (summary.binary_warnings.length) {
    const details = element('details', null, { class: 'opk-binary-warning', open: '' });
    details.append(element('summary', t('security_warning_contains_binary_files_or', {
      0: summary.binary_warnings.length,
    })),
      opkMessages(summary.binary_warnings));
    const ack = element('label', null, { class: 'check opk-binary-ack' });
    const check = element('input', null, { type: 'checkbox' });
    check.checked = !!item.confirmBinaries;
    check.disabled = draft.busy;
    check.onchange = () => editOpkItem(draft, card, check, () => {
      item.confirmBinaries = check.checked;
    });
    ack.append(check, t('i_understand_the_risk_and_confirm_installing_a'));
    card.append(details, ack);
  }
  return card;
}

function renderOpkBatch() {
  const draft = state.opk;
  const items = $('plugin-batch-items');
  const count = draft.uploads.size + draft.deletes.size;
  $('plugin-batch-location').textContent = t('new_uploads_go_to_by_default_closing_the_dialog', {
    0: opkDir(opkPreset(draft)),
  });
  $('plugin-batch-input').disabled = draft.busy;
  $('plugin-batch-clear').disabled = draft.busy || !count;
  $('plugin-batch-validate').disabled = draft.busy || !count;
  $('plugin-batch-validate').classList.toggle('primary', !draft.plan);
  $('plugin-batch-validate').textContent = draft.plan
    ? t('revalidate')
    : t('confirm_upload_delete', {
      0: draft.uploads.size, 1: draft.deletes.size,
    });
  const feedback = $('plugin-batch-feedback');
  feedback.replaceChildren();
  if (draft.busy) feedback.append(element('p', 'processing', { class: 'opk-batch-status-msg' }));
  if (draft.feedback.length) feedback.append(opkMessages(draft.feedback));
  items.replaceChildren();
  if (count) {
    const summaryBar = element('div', null, { class: 'opk-batch-summary' });
    summaryBar.append(rawElement('span', t('opk_batch_summary_counts', {
      0: draft.uploads.size, 1: draft.deletes.size,
    }), { class: 'mono' }));
    items.append(summaryBar);
  }
  if (draft.uploads.size) {
    const uploads = element('section', null, { class: 'opk-batch-group', 'aria-labelledby': 'opk-uploads-title' });
    const uHead = element('div', null, { class: 'opk-group-head' });
    uHead.append(
      element('h3', 'opks_to_upload', { id: 'opk-uploads-title' }),
      rawElement('span', String(draft.uploads.size), { class: 'market-chip-count mono' }),
    );
    const uList = element('div', null, { class: 'opk-group-list' });
    for (const [index, item] of [...draft.uploads.values()].entries()) {
      uList.append(renderOpkUpload(item, draft, index));
    }
    uploads.append(uHead, uList);
    items.append(uploads);
  }
  if (draft.deletes.size) {
    const deletes = element('section', null, { class: 'opk-batch-group', 'aria-labelledby': 'opk-deletes-title' });
    const dHead = element('div', null, { class: 'opk-group-head' });
    dHead.append(
      element('h3', 'opks_to_delete', { id: 'opk-deletes-title' }),
      rawElement('span', String(draft.deletes.size), { class: 'market-chip-count mono' }),
    );
    const dList = element('div', null, { class: 'opk-group-list' });
    for (const path of draft.deletes) {
      const card = element('section', null, { class: 'opk-card opk-batch-card is-delete' });
      const item = draft.inventory?.opks.find((opk) => opk.path === path);
      const head = element('div', null, { class: 'opk-batch-card-head' });
      const titleWrap = element('div', null, { class: 'opk-batch-card-title' });
      titleWrap.append(
        rawElement('h3', item ? `${item.name || item.filename} / ${opkVersion(item)}` : t('opk_pending_deletion')),
        element('span', 'opk_status_pending_delete', { class: 'market-flag is-danger' }),
      );
      const undo = button('undo_deletion', () => {
        draft.deletes.delete(path);
        invalidateOpkPlan(draft);
        renderOpkFiles();
        renderOpkBatch();
        $('plugin-batch-input').focus();
      }, 'opk-batch-card-remove');
      undo.disabled = draft.busy;
      head.append(titleWrap, undo);
      card.append(head, rawElement('code', path, { class: 'opk-file-path' }));
      const errors = draft.itemErrors[path] || [];
      if (errors.length) {
        card.classList.add('has-errors');
        card.append(opkMessages(errors, 'opk-errors'));
      }
      dList.append(card);
    }
    deletes.append(dHead, dList);
    items.append(deletes);
  }
  if (!count) items.append(element('p', 'no_changes_in_the_draft', { class: 'hint opk-batch-empty' }));
  updateOpkFilesBadge();
  renderOpkReview();
}

function renderOpkReview() {
  const draft = state.opk;
  const errors = $('plugin-batch-errors');
  errors.replaceChildren();
  const messages = [...(draft.loadError ? [draft.loadError] : []), ...draft.errors];
  if (messages.length) errors.append(opkMessages(messages, 'opk-errors'));
  const preview = $('plugin-batch-plan');
  const confirm = $('plugin-batch-confirm');
  confirm.disabled = draft.busy;
  confirm.hidden = preview.hidden = !draft.plan;
  preview.replaceChildren();
  if (!draft.plan) return;
  const head = element('div', null, { class: 'opk-plan-head' });
  head.append(
    element('h3', 'final_change_preview', { id: 'plugin-batch-plan-title' }),
    element('p', 'confirming_modifies_files_on_disk_reload', { class: 'hint' }),
  );
  preview.append(head);
  const groups = element('div', null, { class: 'opk-plan-groups' });
  for (const [key, meta] of Object.entries({
    will_write: { title: 'write', tone: 'is-success' },
    will_overwrite: { title: 'overwrite', tone: 'is-accent' },
    will_delete: { title: 'delete_2', tone: 'is-danger' },
    will_dedup_delete: { title: 'deduplicate_and_delete', tone: 'is-warning' },
    warnings: { title: 'warnings', tone: 'is-warning' },
  })) {
    const paths = draft.plan.plan[key];
    if (paths.length) {
      const group = element('div', null, { class: 'opk-plan-group' });
      const gHead = element('div', null, { class: 'opk-plan-group-head' });
      gHead.append(rawElement('span', t('text_2', { 0: t(meta.title), 1: paths.length }), {
        class: `market-flag ${meta.tone}`,
      }));
      group.append(gHead, opkMessages(paths));
      groups.append(group);
    }
  }
  if (groups.childElementCount) preview.append(groups);
}

async function openOpkBatch() {
  const dialog = $('plugin-batch-dialog');
  if (!dialog.open) {
    renderOpkBatch();
    openDialogSmooth(dialog);
  }
  await loadOpkFiles();
}

async function withOpkBatch(action) {
  const draft = state.opk;
  if (draft.busy) return;
  draft.busy = true;
  renderOpkBatch();
  try {
    await action(draft);
  } catch (error) {
    if (draft === state.opk && !error.authHandled && !error.authObsolete) draft.errors = [error.message];
  } finally {
    if (draft === state.opk) {
      draft.busy = false;
      renderOpkFiles();
      renderOpkBatch();
    }
  }
}

const opkStagePath = '/api/plugins/upload/stage';

function stageOpkFiles(files) {
  if (!files.length) return;
  return withOpkBatch(async (draft) => {
    invalidateOpkPlan(draft);
    const accepted = [...files].filter((file) => /\.opk$/i.test(file.name));
    draft.feedback = [...files].filter((file) => !/\.opk$/i.test(file.name))
      .map((file) => t('only_opk_files_are_accepted', { 0: file.name }));
    renderOpkBatch();
    for (const file of accepted) {
      const form = new FormData();
      form.append('file', file);
      form.append('target_dir', opkPreset(draft));
      try {
        const summary = await api(opkStagePath, { method: 'POST', body: form });
        draft.uploads.set(summary.upload_id, { summary, target: summary.target_dir });
      } catch (error) {
        if (error.authHandled || error.authObsolete) return;
        draft.feedback.push(`${file.name}：${error.message}`);
      }
      renderOpkBatch();
    }
    if (accepted.length) await loadOpkFiles();
  });
}

function discardOpkUploads(id) {
  return withOpkBatch(async (draft) => {
    invalidateOpkPlan(draft);
    try {
      await api(id ? `${opkStagePath}/${encodeURIComponent(id)}` : opkStagePath, { method: 'DELETE' });
    } catch (error) {
      if (error.status !== 404 || !id) throw error;
    }
    if (id) draft.uploads.delete(id);
    else {
      draft.uploads.clear();
      draft.deletes.clear();
      draft.feedback = [];
    }
    await loadOpkFiles();
  });
}

function reviewOpkBatch(commit) {
  return withOpkBatch(async (draft) => {
    if ((!draft.inventory || draft.loadError) && !await loadOpkFiles()) return;
    if (commit && !draft.plan) return;
    const body = commit ? draft.plan.body : {
      revision: draft.inventory.revision,
      uploads: [...draft.uploads.values()].map((item) => ({
        upload_id: item.summary.upload_id,
        target_dir: item.target,
        keep_dir: item.keep,
        confirm_binaries: !!item.confirmBinaries,
      })),
      deletes: [...draft.deletes],
    };
    invalidateOpkPlan(draft);
    let result;
    try {
      result = await api(`/api/plugins/batch/${commit ? 'commit' : 'validate'}`, { method: 'POST', body });
    } catch (error) {
      if (error.authHandled || error.authObsolete) return;
      if (error.status === 409 && error.data?.conflict) {
        const refreshed = await loadOpkFiles();
        if (draft === state.opk) draft.errors = [refreshed
          ? 'the_file_list_was_refreshed_check_the_draft'
          : 'the_file_list_changed_refresh_then_revalidate'];
        return;
      }
      if (!error.data) throw error;
      result = error.data;
    }
    if (!commit && !opkUploadsMatch(body, draft.uploads)) {
      draft.errors = [t('the_plugin_file_list_changed_revalidate_and')];
      return;
    }
    if (result.market_checks) draft.marketChecks = result.market_checks;
    if (!result.ok) {
      draft.itemErrors = result.item_errors || {};
      if (!result.applied) {
        draft.errors = result.errors?.length ? result.errors : [result.error || t('the_batch_did_not_pass_check_the_marked_items')];
        return;
      }
      draft.errors = result.error ? [result.error] : [t('some_changes_failed_check_the_details_below')];
      for (const item of result.applied) {
        if (item.ok && item.action === 'write') draft.uploads.delete(item.upload_id);
        if (item.ok && item.action === 'delete') draft.deletes.delete(item.path);
        if (!item.ok) draft.errors.push(t('text_4', {
          0: item.path, 1: item.error || t('operation_failed'),
        }));
      }
    } else if (commit) {
      draft.uploads.clear();
      draft.deletes.clear();
      draft.feedback = [];
    } else {
      draft.plan = { body, plan: result.plan };
      return;
    }
    if (typeof result.reload_required === 'boolean') draft.inventory.reload_required = result.reload_required;
    await loadOpkFiles();
    if (draft === state.opk && result.ok) {
      $('plugin-batch-dialog').close();
      notify(t('plugin_file_changes_committed'), { kind: 'success' });
    }
  }).then(() => {
    if ($('plugin-batch-dialog').open && state.opk.plan) $('plugin-batch-plan').focus();
  });
}
function applyPluginTabUi(tab) {
  const changed = pluginTabBootInitialized && state.pluginTab !== tab;
  state.pluginTab = tab;
  for (const node of document.querySelectorAll('[data-plugin-tab]')) {
    const active = node.dataset.pluginTab === tab;
    const pane = $(node.getAttribute('aria-controls'));
    node.classList.toggle('active', active);
    node.setAttribute('aria-selected', String(active));
    node.tabIndex = active ? 0 : -1;
    if (node.dataset.pluginTab === 'files') node.setAttribute('aria-expanded', String(active));
    if (pane) {
      pane.hidden = !active;
      if (!active) pane.classList.remove('is-entering');
      else if (changed) restartMotionClass(pane, 'is-entering', 200);
    }
  }
  syncSegmentedIndicator(document.querySelector('.plugin-tabs'), { immediate: !pluginTabBootInitialized });
  pluginTabBootInitialized = true;
}

async function switchPluginTab(tab) {
  setPluginOptionsOpen(false, { immediate: true });
  closeMarketMoreActions({ immediate: true });
  applyPluginTabUi(tab);
  rememberPluginTab();
  updateBackToTop();
  if (state.pluginTab === 'files') {
    await loadOpkFiles();
    updateBackToTop();
  } else if (state.pluginTab === 'market') {
    await openMarketTab();
    updateBackToTop();
  }
}

function setPluginOptionsOpen(open, { restoreFocus = false, immediate = false } = {}) {
  const toggle = $('plugin-options-toggle');
  const popover = $('plugin-options-popover');
  if (!toggle || !popover) return;
  const next = Boolean(open);
  toggle.setAttribute('aria-expanded', String(next));
  if (next) {
    cancelMotion(popover);
    popover.classList.remove('is-closing');
    popover.hidden = false;
  } else {
    hideWithMotion(popover, { durationMs: 140, immediate });
    if (restoreFocus) toggle.focus({ preventScroll: true });
  }
}

for (const node of document.querySelectorAll('[data-plugin-tab]')) {
  bind(node.id, () => switchPluginTab(node.dataset.pluginTab));
  bind(node.id, (event) => {
    const tabs = [...node.parentElement.querySelectorAll('[data-plugin-tab]')];
    const index = tabs.indexOf(node);
    let next;
    switch (event.key) {
      case 'ArrowLeft': next = tabs[(index + tabs.length - 1) % tabs.length]; break;
      case 'ArrowRight': next = tabs[(index + 1) % tabs.length]; break;
      case 'Home': next = tabs[0]; break;
      case 'End': next = tabs.at(-1); break;
      default: return;
    }
    event.preventDefault();
    next.focus({ preventScroll: true });
    return switchPluginTab(next.dataset.pluginTab);
  }, 'keydown');
}
applyPluginTabUi(state.pluginTab);
if ($('plugin-options-toggle')) {
  bind('plugin-options-toggle', () => {
    const popover = $('plugin-options-popover');
    if (popover) setPluginOptionsOpen(popover.hidden || popover.classList.contains('is-closing'));
  });
}
if ($('plugin-search')) {
  bind('plugin-search', (event) => {
    state.pluginSearch = event.currentTarget.value.trim();
    renderPlugins();
  }, 'input');
}
if ($('market-upload-opk')) {
  bind('market-upload-opk', () => openOpkBatch());
}
if ($('market-open-files')) {
  bind('market-open-files', () => switchPluginTab('files'));
}
bind('upload-plugin', () => openOpkBatch());
bind('plugin-files-review', () => openOpkBatch());
bind('reload-plugin-files', () => runAction('reload', '/api/plugins/reload', t('reloading_plugins')));
bind('plugin-files-filter', () => {
  state.opk.filter = $('plugin-files-filter').value;
  renderOpkFiles();
}, 'change');
if ($('plugin-files-search-toggle')) {
  bind('plugin-files-search-toggle', () => {
    const search = $('plugin-files-search');
    if (!search) return;
    toggleOpkSearch(search.hidden || search.classList.contains('is-closing'));
    renderOpkFiles();
  });
}
if ($('plugin-files-search')) {
  bind('plugin-files-search', (event) => {
    state.opk.search = event.currentTarget.value.trim();
    renderOpkFiles();
  }, 'input');
}
if ($('plugin-files-select-all')) {
  bind('plugin-files-select-all', (event) => {
    const draft = state.opk;
    if (draft.busy) return;
    const checked = event.currentTarget.checked;
    const selectable = filteredOpkFiles().filter((item) => !draft.deletes.has(item.path));
    for (const item of selectable) {
      if (checked) draft.selected.add(item.path);
      else draft.selected.delete(item.path);
    }
    for (const card of $('plugin-file-rows').querySelectorAll('.opk-file-card')) {
      const input = card.querySelector('.opk-file-select');
      if (!input || input.disabled) continue;
      input.checked = checked;
      card.classList.toggle('is-selected', checked);
    }
    renderOpkSelection();
  }, 'change');
}
bind('plugin-files-delete-selected', () => queueOpkDeletes(selectedOpks().map((item) => item.path)));
bind('plugin-batch-input', (event) => {
  const files = [...event.target.files];
  event.target.value = '';
  return stageOpkFiles(files);
}, 'change');
bind('plugin-batch-validate', () => reviewOpkBatch(false));
bind('plugin-batch-confirm', () => reviewOpkBatch(true));
bind('plugin-batch-clear', () => discardOpkUploads());
function hasDraggedFiles(event) {
  const types = event?.dataTransfer?.types;
  return Boolean(types && Array.from(types).includes('Files'));
}

function isOpkBatchDialogOpen() {
  const dialog = $('plugin-batch-dialog');
  return Boolean(dialog?.open && !dialog.classList.contains('is-closing'));
}

function isOpkBatchDropActive() {
  if ($('shell')?.hidden) return false;
  if (isOpkBatchDialogOpen()) return true;
  if (state.page !== 'plugins') return false;
  if (typeof document.querySelector === 'function'
      && document.querySelector('dialog[open]:not(#plugin-batch-dialog)')) {
    return false;
  }
  return true;
}

function setOpkBatchDragActive(active) {
  const dialogOpen = isOpkBatchDialogOpen();
  $('plugin-batch-dialog')?.classList.toggle('is-file-dragover', active && dialogOpen);
  $('plugin-batch-drop')?.classList.toggle('dragging', active && dialogOpen);
  $('plugins')?.classList.toggle('is-file-dragover', active && !dialogOpen);
}

function resetOpkBatchDragState() {
  opkBatchDragDepth = 0;
  setOpkBatchDragActive(false);
}

function handleOpkBatchDrop(files) {
  if (!files?.length) return;
  const dialog = $('plugin-batch-dialog');
  if (dialog && (!dialog.open || dialog.classList.contains('is-closing'))) {
    renderOpkBatch();
    openDialogSmooth(dialog);
  }
  return stageOpkFiles(files);
}

document.addEventListener('dragenter', (event) => {
  if (!isOpkBatchDropActive() || !hasDraggedFiles(event)) return;
  event.preventDefault();
  opkBatchDragDepth += 1;
  setOpkBatchDragActive(true);
});
document.addEventListener('dragover', (event) => {
  if (!isOpkBatchDropActive() || !hasDraggedFiles(event)) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
  setOpkBatchDragActive(true);
});
document.addEventListener('dragleave', (event) => {
  if (opkBatchDragDepth === 0) return;
  if (!hasDraggedFiles(event) && !isOpkBatchDropActive()) {
    resetOpkBatchDragState();
    return;
  }
  opkBatchDragDepth = Math.max(0, opkBatchDragDepth - 1);
  if (opkBatchDragDepth === 0) setOpkBatchDragActive(false);
});
document.addEventListener('drop', (event) => {
  if (!isOpkBatchDropActive() || !hasDraggedFiles(event)) {
    if (opkBatchDragDepth > 0) resetOpkBatchDragState();
    return;
  }
  event.preventDefault();
  resetOpkBatchDragState();
  return handleOpkBatchDrop(event.dataTransfer?.files || []);
});
document.addEventListener('dragend', resetOpkBatchDragState);
window.addEventListener('blur', resetOpkBatchDragState);

// ==================== 插件市场（WebUI 原生同步页） ====================

const MARKET_PAGE_SIZE = 24;
const MARKET_POLL_INTERVAL_MS = 10 * 60 * 1000;
const MARKET_VISIBILITY_STALE_MS = 5 * 60 * 1000;
const MARKET_PROBE_CACHE_MS = 15 * 60 * 1000;
const MARKET_BREAKER_MS = 5 * 60 * 1000;
const MARKET_RTT_BAND_MS = 80;
const MARKET_MAX_FILE_BYTES = 100 * 1024 * 1024;
const MARKET_MAX_INDEX_BYTES = 16 * 1024 * 1024;
const MARKET_MAX_DETAIL_BYTES = 4 * 1024 * 1024;
const MARKET_MAX_MIRRORS_BYTES = 1024 * 1024;

const MARKET_CATEGORIES = [
  { id: 'core', key: 'market_cat_core' },
  { id: 'trpg', key: 'market_cat_trpg' },
  { id: 'utility', key: 'market_cat_utility' },
  { id: 'entertainment', key: 'market_cat_entertainment' },
  { id: 'admin', key: 'market_cat_admin' },
  { id: 'adapter', key: 'market_cat_adapter' },
  { id: 'webui', key: 'market_cat_webui' },
  { id: 'other', key: 'market_cat_other' },
];
const MARKET_CATEGORY_KEY_MAP = Object.fromEntries(MARKET_CATEGORIES.map((c) => [c.id, c.key]));
const MARKET_CATEGORY_ALIASES = new Map([
  ...MARKET_CATEGORIES.map((c) => [c.id, c.id]),
  ['核心组件', 'core'],
  ['跑团与规则', 'trpg'],
  ['实用工具', 'utility'],
  ['娱乐互动', 'entertainment'],
  ['群管与运维', 'admin'],
  ['平台扩展', 'adapter'],
  ['protocol', 'adapter'],
  ['协议供应', 'adapter'],
  ['平台与桥接', 'adapter'],
  ['界面增强', 'webui'],
  ['其他', 'other'],
]);

const MARKET_TRUST_TIERS = [
  { id: 'official', key: 'market_trust_official', rank: 0 },
  { id: 'verified', key: 'market_trust_verified', rank: 1 },
  { id: 'community', key: 'market_trust_community', rank: 2 },
];
const MARKET_TRUST_KEY_MAP = Object.fromEntries(MARKET_TRUST_TIERS.map((x) => [x.id, x.key]));
const MARKET_TRUST_RANK = Object.fromEntries(MARKET_TRUST_TIERS.map((x) => [x.id, x.rank]));

const MARKET_STATUSES = [
  { id: 'active', key: 'market_status_active' },
  { id: 'deprecated', key: 'market_status_deprecated' },
  { id: 'unlisted', key: 'market_status_unlisted' },
  { id: 'blocked', key: 'market_status_blocked' },
];
const MARKET_STATUS_KEY_MAP = Object.fromEntries(MARKET_STATUSES.map((x) => [x.id, x.key]));

const MARKET_SORT_OPTIONS = [
  { id: 'published_at', key: 'market_sort_published_at' },
  { id: 'name', key: 'market_sort_name' },
  { id: 'namespace', key: 'market_sort_namespace' },
  { id: 'trust', key: 'market_sort_trust' },
];

const MARKET_TAG_KEYS = {
  olivadice: 'market_tag_olivadice',
  olivos: 'market_tag_olivos',
  official: 'market_tag_official',
  ai: 'market_tag_ai',
  dice: 'market_tag_dice',
};

const MARKET_LOCAL_FILTERS = [
  { id: 'updatable', key: 'market_local_updatable' },
  { id: 'installed', key: 'market_local_installed' },
  { id: 'not_installed', key: 'market_local_not_installed' },
  { id: 'compatible', key: 'market_local_compatible' },
];

const warnedMarketEnums = new Set();

function warnUnknownMarketEnum(kind, value) {
  const token = `${kind}:${value}`;
  if (value && !warnedMarketEnums.has(token)) {
    warnedMarketEnums.add(token);
    console.warn(`[OlivOS Market] Unknown ${kind} enum value:`, value);
  }
}

function marketCategoryLabel(id) {
  if (Object.hasOwn(MARKET_CATEGORY_KEY_MAP, id)) return t(MARKET_CATEGORY_KEY_MAP[id]);
  warnUnknownMarketEnum('category', id);
  return String(id || '');
}

function marketTrustLabel(id) {
  if (Object.hasOwn(MARKET_TRUST_KEY_MAP, id)) return t(MARKET_TRUST_KEY_MAP[id]);
  warnUnknownMarketEnum('trust_tier', id);
  return String(id || '');
}

function marketStatusLabel(id) {
  if (Object.hasOwn(MARKET_STATUS_KEY_MAP, id)) return t(MARKET_STATUS_KEY_MAP[id]);
  warnUnknownMarketEnum('status', id);
  return String(id || '');
}

function marketTagLabel(tag) {
  if (Object.hasOwn(MARKET_TAG_KEYS, tag)) return t(MARKET_TAG_KEYS[tag]);
  return String(tag || '');
}

function isMarketCategoryTag(tag) {
  return MARKET_CATEGORY_ALIASES.has(tag);
}

function resolveMarketCategories(category, tags = []) {
  const out = [];
  const add = (id) => {
    if (id && !out.includes(id)) out.push(id);
  };
  add(MARKET_CATEGORY_ALIASES.get(category) || category || 'other');
  for (const tag of tags) {
    const mapped = MARKET_CATEGORY_ALIASES.get(tag);
    if (mapped) add(mapped);
  }
  return out;
}

function normalizeMarketCategoryList(categories, category, tags = []) {
  const source = Array.isArray(categories) && categories.length
    ? categories
    : resolveMarketCategories(category, tags);
  const out = [];
  for (const item of source) {
    const mapped = MARKET_CATEGORY_ALIASES.get(item) || item;
    if (mapped && !out.includes(mapped)) out.push(mapped);
  }
  return out.length ? out : ['other'];
}

function defaultMarketFilters() {
  return {
    q: '',
    sourceId: '',
    localStates: [],
    categories: [],
    tiers: [],
    statuses: ['active'],
    tags: [],
    sort: 'published_at',
    page: 1,
  };
}

function newMarketState() {
  return {
    initialized: false,
    loading: false,
    error: '',
    errorDetails: [],
    view: 'home',
    lastListView: 'browse',
    lastBundleListView: 'bundles',
    lastDetailOrigin: null,
    config: null,
    persistedConfig: null,
    configRevision: null,
    overrides: {},
    configError: null,
    runtime: null,
    catalog: null,
    cacheMirrors: null,
    lastCheckedAt: 0,
    requestSeq: 0,
    featuredSeed: 0,
    featuredNamespace: '',
    featuredBundleKey: '',
    filters: defaultMarketFilters(),
    filterQuery: '',
    collapsedFilterGroups: new Set(),
    mobileFiltersOpen: false,
    selectedSourceByPlugin: new Map(),
    selectedSourceByBundle: new Map(),
    detailNamespace: '',
    detailSourceId: '',
    detailLoading: false,
    detailError: '',
    detailRequestSeq: 0,
    detailCache: new Map(),
    bundleId: '',
    bundleSourceId: '',
    bundleLoading: false,
    bundleError: '',
    bundleRequestSeq: 0,
    bundleDetailCache: new Map(),
    downloadingBundles: new Set(),
    frontendProbes: {},
    frontendProbeExpiresAt: 0,
    probing: false,
    frontendBreaker: new Map(),
    tasks: new Map(),
    clearedTaskIds: new Set(),
    frontendControllers: new Map(),
    settingsDraftSources: [],
    settingsSaving: false,
    pollTimer: null,
  };
}

function stopMarketTimers() {
  if (state.market?.pollTimer) {
    clearInterval(state.market.pollTimer);
    state.market.pollTimer = null;
  }
}

function resetMarketState() {
  if (state.market) {
    stopMarketTimers();
    for (const ctrl of state.market.frontendControllers.values()) {
      try {
        ctrl.abort();
      } catch {
        // 忽略退出时中断异常
      }
    }
  }
  state.market = newMarketState();
}

function safeMarketHttpsUrl(value) {
  return typeof value === 'string' && /^https:\/\/[^\s]+$/i.test(value) ? value : '';
}

function sanitizeMarketHost(url) {
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return 'unknown-host';
  }
}

function parseMarketDate(value) {
  if (typeof value !== 'string') return null;
  const raw = value.trim();
  if (!raw || /^\d{4}-\d{2}-\d{2}$/.test(raw)) return null;
  const date = new Date(raw.includes('T') ? raw : raw.replace(' ', 'T'));
  return Number.isFinite(date.getTime()) ? date : null;
}

function formatLocalMarketDate(date) {
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${date.getFullYear()}-${month}-${day}`;
}

function formatMarketDate(value) {
  if (typeof value !== 'string' || !value.trim()) return t('market_unknown');
  const raw = value.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const date = parseMarketDate(raw);
  return date ? formatLocalMarketDate(date) : raw;
}

function formatMarketDateTime(value) {
  if (typeof value !== 'string' || !value.trim()) return t('market_unknown');
  const raw = value.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const date = parseMarketDate(raw);
  if (!date) return raw;
  const hours = String(date.getHours()).padStart(2, '0');
  const minutes = String(date.getMinutes()).padStart(2, '0');
  const seconds = String(date.getSeconds()).padStart(2, '0');
  return `${formatLocalMarketDate(date)} ${hours}:${minutes}:${seconds}`;
}

function shortMarketHash(value) {
  if (typeof value !== 'string' || value.length <= 20) return value || '—';
  return `${value.slice(0, 12)}…${value.slice(-6)}`;
}

// 纯 JS SHA-256 兜底（供非安全上下文局域网 HTTP 访问 WebUI 时计算校验和）
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function sha256FallbackHex(bytes) {
  const len = bytes.length;
  const bitLenHi = Math.floor((len * 8) / 0x100000000);
  const bitLenLo = (len * 8) >>> 0;
  const paddedLen = (((len + 9 + 63) >> 6) << 6);
  const buf = new Uint8Array(paddedLen);
  buf.set(bytes);
  buf[len] = 0x80;
  const view = new DataView(buf.buffer);
  view.setUint32(paddedLen - 8, bitLenHi, false);
  view.setUint32(paddedLen - 4, bitLenLo, false);

  let h0 = 0x6a09e667, h1 = 0xbb67ae85, h2 = 0x3c6ef372, h3 = 0xa54ff53a;
  let h4 = 0x510e527f, h5 = 0x9b05688c, h6 = 0x1f83d9ab, h7 = 0x5be0cd19;
  const w = new Uint32Array(64);

  for (let offset = 0; offset < paddedLen; offset += 64) {
    for (let i = 0; i < 16; i += 1) w[i] = view.getUint32(offset + i * 4, false);
    for (let i = 16; i < 64; i += 1) {
      const s0 = ((w[i - 15] >>> 7) | (w[i - 15] << 25)) ^
        ((w[i - 15] >>> 18) | (w[i - 15] << 14)) ^ (w[i - 15] >>> 3);
      const s1 = ((w[i - 2] >>> 17) | (w[i - 2] << 15)) ^
        ((w[i - 2] >>> 19) | (w[i - 2] << 13)) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let a = h0, b = h1, c = h2, d = h3, e = h4, f = h5, g = h6, h = h7;
    for (let i = 0; i < 64; i += 1) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + temp1) >>> 0;
      d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
    }
    h0 = (h0 + a) >>> 0; h1 = (h1 + b) >>> 0; h2 = (h2 + c) >>> 0; h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0; h5 = (h5 + f) >>> 0; h6 = (h6 + g) >>> 0; h7 = (h7 + h) >>> 0;
  }
  return [h0, h1, h2, h3, h4, h5, h6, h7]
    .map((n) => n.toString(16).padStart(8, '0'))
    .join('');
}

async function computeSha256Hex(uint8Bytes) {
  const bytes = uint8Bytes instanceof Uint8Array ? uint8Bytes : new Uint8Array(uint8Bytes);
  if (globalThis.crypto?.subtle?.digest) {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
  }
  return sha256FallbackHex(bytes);
}

function isFrontendNodeBroken(key) {
  const until = state.market.frontendBreaker.get(key) || 0;
  if (until <= Date.now()) {
    state.market.frontendBreaker.delete(key);
    return false;
  }
  return true;
}

function tripFrontendNode(key) {
  if (key) state.market.frontendBreaker.set(key, Date.now() + MARKET_BREAKER_MS);
}

function clearFrontendNode(key) {
  if (key) state.market.frontendBreaker.delete(key);
}

function rewriteMarketUrl(originUrl, mirror) {
  if (!mirror || mirror.type === 'direct') return originUrl;
  if (mirror.type === 'prefix') {
    const base = String(mirror.base_url || '');
    return (base.endsWith('/') ? base : `${base}/`) + originUrl;
  }
  if (mirror.type === 'template') {
    return String(mirror.template || '')
      .replaceAll('{url_encoded}', encodeURIComponent(originUrl))
      .replaceAll('{url}', originUrl);
  }
  return originUrl;
}

function isMarketCorsBlocked(url, mirror = null) {
  const host = sanitizeMarketHost(url);
  if (mirror) {
    if (mirror.cors_hint === 'blocked') return true;
    if (mirror.cors_hint === 'raw_only') return host !== 'raw.githubusercontent.com';
    return false;
  }
  return host === 'github.com' || host === 'www.github.com' || host === 'objects.githubusercontent.com';
}

function sortMarketMirrors(mirrors, probeMap = {}) {
  const withRtt = [];
  const withoutRtt = [];
  for (const m of mirrors) {
    const p = probeMap[m.id];
    if (p && p.ok && typeof p.rtt_ms === 'number' && Number.isFinite(p.rtt_ms) && p.rtt_ms >= 0) {
      withRtt.push([p.rtt_ms, m]);
    } else {
      withoutRtt.push(m);
    }
  }
  withRtt.sort((a, b) => a[0] - b[0] || (a[1].priority ?? 100) - (b[1].priority ?? 100) || a[1].id.localeCompare(b[1].id));
  const ordered = [];
  let band = [];
  let anchor = null;
  const flushBand = () => {
    if (!band.length) return;
    band.sort((a, b) => (a[1].priority ?? 100) - (b[1].priority ?? 100) || a[0] - b[0] || a[1].id.localeCompare(b[1].id));
    for (const pair of band) ordered.push(pair[1]);
    band = [];
  };
  for (const pair of withRtt) {
    if (anchor === null || pair[0] - anchor <= MARKET_RTT_BAND_MS) {
      if (anchor === null) anchor = pair[0];
      band.push(pair);
    } else {
      flushBand();
      band.push(pair);
      anchor = pair[0];
    }
  }
  flushBand();
  withoutRtt.sort((a, b) => (a.priority ?? 100) - (b.priority ?? 100) || a.id.localeCompare(b.id));
  return [...ordered, ...withoutRtt];
}

function currentMarketProbes(mode = currentMarketDownloadMode(), mirrorsDoc = null) {
  if (mode === 'frontend' && Date.now() < state.market.frontendProbeExpiresAt) {
    return state.market.frontendProbes;
  }
  const backendMap = {};
  const mirrors = mirrorsDoc?.mirrors
    || state.market.catalog?.mirrors?.mirrors
    || state.market.cacheMirrors?.mirrors
    || [];
  for (const m of mirrors) {
    if (m.probe_result) backendMap[m.id] = m.probe_result;
  }
  return backendMap;
}

function assembleMarketFrontendCandidates(asset, mirrorsDoc = null, options = {}) {
  const mirrorCfg = state.market.config?.mirror || { strategy: 'auto', selected_id: '' };
  const strategy = mirrorCfg.strategy || 'auto';
  const selectedId = (mirrorCfg.selected_id || '').trim();
  const originUrl = safeMarketHttpsUrl(asset?.origin_url);
  const originHost = originUrl ? sanitizeMarketHost(originUrl) : '';
  const allowRewrite = Boolean(asset?.allow_proxy_rewrite);
  const candidates = [];
  const seen = new Set();

  const push = (url, mirrorId, breakerKey) => {
    const cleaned = safeMarketHttpsUrl(url);
    if (!cleaned || seen.has(cleaned)) return;
    const isDirect = mirrorId === 'direct' || String(mirrorId).startsWith('direct:');
    if (!(options.ignoreDirectBreaker && isDirect) && isFrontendNodeBroken(breakerKey)) return;
    seen.add(cleaned);
    candidates.push({
      url: cleaned,
      mirror_id: mirrorId,
      breaker_key: breakerKey,
      host: sanitizeMarketHost(cleaned),
    });
  };

  for (const dUrl of asset?.direct_urls || []) {
    const host = sanitizeMarketHost(dUrl);
    push(dUrl, `direct:${host}`, `direct:${host}`);
  }
  if (!originUrl) return candidates;

  if (strategy === 'direct') {
    push(originUrl, 'direct', 'mirror:direct');
    return candidates;
  }

  const allMirrors = mirrorsDoc?.mirrors
    || state.market.catalog?.mirrors?.mirrors
    || state.market.cacheMirrors?.mirrors
    || [];
  const probes = currentMarketProbes('frontend', mirrorsDoc);
  const applicable = [];
  for (const m of allMirrors) {
    if (m.enabled === false) continue;
    const applies = (m.applies_to || []).map((h) => String(h).toLowerCase());
    if (!applies.includes(originHost)) continue;
    if (m.type === 'direct') continue;
    if (!allowRewrite) continue;
    if (isMarketCorsBlocked(originUrl, m)) continue;
    applicable.push(m);
  }

  let sorted = sortMarketMirrors(applicable, probes);
  if (strategy === 'manual' && selectedId) {
    if (selectedId === 'direct') {
      if (!isMarketCorsBlocked(originUrl)) push(originUrl, 'direct', 'mirror:direct');
    } else {
      sorted = [
        ...sorted.filter((m) => m.id === selectedId),
        ...sorted.filter((m) => m.id !== selectedId),
      ];
    }
  }
  for (const m of sorted) {
    push(rewriteMarketUrl(originUrl, m), m.id, `mirror:${m.id}`);
  }
  if (!isMarketCorsBlocked(originUrl)) {
    push(originUrl, 'direct', 'mirror:direct');
  }
  return candidates;
}

function currentMarketDownloadMode() {
  return state.market.config?.download_mode === 'backend' ? 'backend' : 'frontend';
}

function getMarketInstalledMap() {
  const map = new Map();
  const inv = state.opk.inventory;
  if (inv) {
    for (const src of inv.source_plugins || []) {
      if (!src.namespace || src.parse_error) continue;
      map.set(src.namespace, {
        namespace: src.namespace,
        name: src.name || src.namespace,
        version: String(src.version ?? '0'),
        svn: Number.isInteger(src.svn) ? src.svn : 0,
        is_source: true,
        source_path: src.path || '',
        opk_paths: [],
        parent_dir: src.parent_dir || '',
        loaded: Boolean(src.loaded || state.plugins[src.namespace]),
      });
    }
    for (const opk of inv.opks || []) {
      if (!opk.namespace || opk.parse_error) continue;
      const svn = Number.isInteger(opk.svn) ? opk.svn : 0;
      const existing = map.get(opk.namespace);
      if (!existing) {
        map.set(opk.namespace, {
          namespace: opk.namespace,
          name: opk.name || opk.namespace,
          version: String(opk.version ?? '0'),
          svn,
          is_source: false,
          source_path: null,
          opk_paths: [opk.path],
          parent_dir: opk.parent_dir || '',
          loaded: Boolean(opk.loaded),
        });
      } else {
        if (!existing.opk_paths.includes(opk.path)) existing.opk_paths.push(opk.path);
        if (!existing.is_source && (opk.loaded || (!existing.loaded && svn > existing.svn))) {
          existing.name = opk.name || opk.namespace;
          existing.svn = svn;
          existing.version = String(opk.version ?? existing.version);
          existing.parent_dir = opk.parent_dir || '';
        }
        existing.loaded = existing.loaded || Boolean(opk.loaded);
      }
    }
    return map;
  }
  const rtInstalled = state.market.runtime?.installed || {};
  for (const [ns, info] of Object.entries(rtInstalled)) {
    map.set(ns, { ...info, opk_paths: [...(info.opk_paths || [])] });
  }
  return map;
}

function resolveMarketPluginVariant(plugin, explicitSourceId = '') {
  if (!plugin) return null;
  const chosenId = explicitSourceId || state.market.selectedSourceByPlugin.get(plugin.namespace) || plugin.source_id;
  const variants = Array.isArray(plugin.available_sources) ? plugin.available_sources : [];
  const matched = variants.find((v) => v.source_id === chosenId);
  if (!matched || matched.source_id === plugin.source_id) {
    return {
      ...plugin,
      categories: normalizeMarketCategoryList(plugin.categories, plugin.category, plugin.tags),
    };
  }
  return {
    ...plugin,
    source_id: matched.source_id,
    source_name: matched.source_name,
    source_priority: matched.priority,
    trust_tier: matched.trust_tier,
    status: matched.status,
    status_reason: matched.status_reason,
    detail_url: matched.detail_url,
    summary: matched.summary,
    author: matched.author,
    name: matched.name,
    category: matched.category,
    categories: normalizeMarketCategoryList(matched.categories, matched.category, matched.tags),
    tags: matched.tags || [],
    license: matched.license || '',
    icon_url: matched.icon_url || '',
    links: matched.links || plugin.links,
    latest: matched.latest,
    versions: matched.versions || [],
  };
}

function findMarketPluginByNamespace(namespace, sourceId = '') {
  const raw = (state.market.catalog?.plugins || []).find((p) => p.namespace === namespace);
  return raw ? resolveMarketPluginVariant(raw, sourceId) : null;
}

function resolveMarketBundleVariant(bundle, explicitSourceId = '') {
  if (!bundle) return null;
  const chosenId = explicitSourceId || state.market.selectedSourceByBundle.get(bundle.bundle_id) || bundle.source_id;
  const variants = Array.isArray(bundle.available_sources) ? bundle.available_sources : [];
  const matched = variants.find((v) => v.source_id === chosenId);
  if (!matched || matched.source_id === bundle.source_id) return bundle;
  return {
    ...bundle,
    source_id: matched.source_id,
    source_name: matched.source_name,
    source_priority: matched.priority,
    name: matched.name || bundle.name,
    summary: matched.summary ?? bundle.summary,
    tags: matched.tags || [],
    plugins: matched.plugins || [],
    detail_url: matched.detail_url || '',
  };
}

function findMarketBundleById(bundleId, sourceId = '') {
  const raw = (state.market.catalog?.bundles || []).find((b) => b.bundle_id === bundleId);
  return raw ? resolveMarketBundleVariant(raw, sourceId) : null;
}

function hasValidMarketReleaseAsset(versionInfo) {
  return Boolean(versionInfo && versionInfo.tag && versionInfo.asset?.sha256);
}

function stagedSummarySha256(summary) {
  if (!summary || typeof summary !== 'object') return '';
  const direct = typeof summary.sha256 === 'string' ? summary.sha256.trim().toLowerCase() : '';
  if (direct) return direct;
  return typeof summary.market_meta?.sha256 === 'string' ? summary.market_meta.sha256.trim().toLowerCase() : '';
}

function findStagedUploadForSpec(spec) {
  if (!spec?.namespace) return null;
  const targetSha = typeof spec.sha256 === 'string' ? spec.sha256.trim().toLowerCase() : '';
  for (const upload of state.opk.uploads.values()) {
    const summary = upload?.summary;
    if (!summary || summary.namespace !== spec.namespace) continue;
    const stagedSha = stagedSummarySha256(summary);
    if (targetSha && stagedSha) {
      if (stagedSha === targetSha) return upload;
      continue;
    }
    if (!targetSha && Number.isInteger(spec.svn) && Number.isInteger(summary.svn) && summary.svn >= spec.svn) {
      return upload;
    }
  }
  return null;
}

function stagedItemCoversRelease(stagedItem, release) {
  const summary = stagedItem?.summary;
  if (!summary || !release) return false;
  const releaseSha = typeof release.asset?.sha256 === 'string' ? release.asset.sha256.trim().toLowerCase() : '';
  const stagedSha = stagedSummarySha256(summary);
  if (releaseSha && stagedSha) return stagedSha === releaseSha;
  if (typeof release.svn === 'number' && Number.isInteger(summary.svn)) {
    return summary.svn >= release.svn;
  }
  return Boolean(summary.upload_id);
}

function evaluateMarketBundleMember(member, bundleSourceId = '') {
  const namespace = member?.namespace || '';
  const note = typeof member?.note === 'string' ? member.note.trim() : '';
  const optional = Boolean(member?.optional);
  const plugin = namespace ? findMarketPluginByNamespace(namespace, bundleSourceId) : null;
  const displayName = plugin?.name || namespace;
  if (!plugin) {
    return {
      namespace,
      note,
      optional,
      plugin: null,
      localState: null,
      displayName,
      status: 'unavailable',
      downloadable: false,
      reason: t('market_bundle_member_missing_in_catalog'),
      activeTask: null,
      stagedItem: null,
      stagedReady: false,
    };
  }
  const localState = marketLocalPluginState(plugin);
  const activeTask = activeMarketTaskForPlugin(plugin.namespace);
  const stagedItem = localState.stagedItem || null;
  const stagedReady = Boolean(stagedItem && stagedItemCoversRelease(stagedItem, plugin.latest));
  if (plugin.status === 'blocked') {
    return {
      namespace,
      note,
      optional,
      plugin,
      localState,
      displayName,
      status: 'blocked',
      downloadable: false,
      reason: plugin.status_reason || t('market_status_blocked'),
      activeTask,
      stagedItem,
      stagedReady,
    };
  }
  if (localState.isSource) {
    return {
      namespace,
      note,
      optional,
      plugin,
      localState,
      displayName,
      status: 'source_occupied',
      downloadable: false,
      reason: t('market_source_occupied'),
      activeTask,
      stagedItem,
      stagedReady,
    };
  }
  if (localState.isInstalled && !localState.isUpdatable) {
    return {
      namespace,
      note,
      optional,
      plugin,
      localState,
      displayName,
      status: 'up_to_date',
      downloadable: false,
      reason: t('market_already_installed'),
      activeTask,
      stagedItem,
      stagedReady,
    };
  }
  if (!hasValidMarketReleaseAsset(plugin.latest)) {
    return {
      namespace,
      note,
      optional,
      plugin,
      localState,
      displayName,
      status: 'unavailable',
      downloadable: false,
      reason: t('market_bundle_member_no_release'),
      activeTask,
      stagedItem,
      stagedReady,
    };
  }
  if (localState.isUpdatable) {
    return {
      namespace,
      note,
      optional,
      plugin,
      localState,
      displayName,
      status: 'updatable',
      downloadable: true,
      reason: t('market_installed_updatable_from', {
        0: localState.local.version,
        1: localState.local.svn,
      }),
      activeTask,
      stagedItem,
      stagedReady,
    };
  }
  return {
    namespace,
    note,
    optional,
    plugin,
    localState,
    displayName,
    status: 'missing',
    downloadable: true,
    reason: t('market_local_not_installed'),
    activeTask,
    stagedItem,
    stagedReady,
  };
}

function evaluateMarketBundle(bundle, detail = null) {
  const rawMembers = Array.isArray(detail?.plugins) ? detail.plugins : (bundle?.plugins || []);
  const members = rawMembers.map((member) => evaluateMarketBundleMember(member, bundle?.source_id || ''));
  const counts = {
    total: members.length,
    missing: 0,
    updatable: 0,
    upToDate: 0,
    unavailable: 0,
    staged: 0,
    actionable: 0,
  };
  for (const item of members) {
    if (item.downloadable && item.stagedReady) {
      counts.staged += 1;
    } else if (item.status === 'missing') {
      counts.missing += 1;
      counts.actionable += 1;
    } else if (item.status === 'updatable') {
      counts.updatable += 1;
      counts.actionable += 1;
    } else if (item.status === 'up_to_date') {
      counts.upToDate += 1;
    } else {
      counts.unavailable += 1;
    }
  }
  const downloading = Boolean(
    (bundle?.bundle_id && state.market.downloadingBundles.has(bundle.bundle_id)) ||
    members.some((item) => item.downloadable && Boolean(item.activeTask)),
  );
  return { members, counts, downloading };
}

function marketLocalPluginState(plugin) {
  const installedMap = getMarketInstalledMap();
  const local = installedMap.get(plugin.namespace) || null;
  const stagedItem = [...state.opk.uploads.values()].find((u) => u.summary?.namespace === plugin.namespace) || null;
  const pendingDelete = Boolean(
    local && !local.is_source && local.opk_paths.length &&
    local.opk_paths.every((p) => state.opk.deletes.has(p)),
  );
  const latestSvn = plugin.latest?.svn;
  const isSource = Boolean(local?.is_source);
  const isInstalled = Boolean(local && !pendingDelete);
  const isUpdatable = Boolean(
    local && !isSource && !pendingDelete &&
    typeof latestSvn === 'number' && latestSvn > local.svn,
  );
  const currentOlivosSvn = state.market.runtime?.olivos_svn ?? null;
  const minSvn = plugin.latest?.min_olivos_svn || 0;
  const maxSvn = plugin.latest?.max_olivos_svn;
  const compatible = currentOlivosSvn === null || (
    currentOlivosSvn >= minSvn && (maxSvn === null || maxSvn === undefined || currentOlivosSvn <= maxSvn)
  );
  return {
    local,
    stagedItem,
    pendingDelete,
    isSource,
    isInstalled,
    isUpdatable,
    compatible,
  };
}

function collectMarketDependencyChain(rootPlugin, versionInfo = null) {
  const installedMap = getMarketInstalledMap();
  const stagedByNs = new Map();
  for (const item of state.opk.uploads.values()) {
    if (item.summary?.namespace) {
      stagedByNs.set(item.summary.namespace, Number.isInteger(item.summary.svn) ? item.summary.svn : 0);
    }
  }
  const visited = new Set([rootPlugin.namespace]);
  const installable = [];
  const unresolvable = [];

  function walk(plugin, ver) {
    const deps = ver?.dependencies?.plugins || plugin.latest?.dependencies?.plugins || [];
    for (const dep of deps) {
      const ns = dep?.namespace;
      if (!ns) continue;
      const minSvn = Number.isInteger(dep.min_svn) ? dep.min_svn : 0;
      const local = installedMap.get(ns);
      const stagedSvn = stagedByNs.get(ns);
      const effectiveSvn = stagedSvn !== undefined ? stagedSvn : (local ? local.svn : null);
      if (effectiveSvn !== null && effectiveSvn >= minSvn) continue;
      if (visited.has(ns)) continue;
      visited.add(ns);
      if (local?.is_source) {
        unresolvable.push({ namespace: ns, reason: t('market_source_occupied') });
        continue;
      }
      const depPlugin = findMarketPluginByNamespace(ns, plugin.source_id) || findMarketPluginByNamespace(ns);
      if (!depPlugin || depPlugin.status === 'blocked') {
        unresolvable.push({ namespace: ns, reason: t('market_dep_not_in_catalog') });
        continue;
      }
      if (!hasValidMarketReleaseAsset(depPlugin.latest)) {
        unresolvable.push({ namespace: ns, reason: t('market_bundle_member_no_release') });
        continue;
      }
      walk(depPlugin, depPlugin.latest);
      installable.push({ plugin: depPlugin, versionInfo: depPlugin.latest });
    }
  }

  walk(rootPlugin, versionInfo || rootPlugin.latest);
  return { installable, unresolvable };
}

function findReverseDependentsOfInstalled(targetNamespace) {
  const installedMap = getMarketInstalledMap();
  const dependents = [];
  for (const [ns] of installedMap.entries()) {
    if (ns === targetNamespace) continue;
    const marketEntry = findMarketPluginByNamespace(ns);
    const reqs = marketEntry?.latest?.dependencies?.plugins || [];
    if (reqs.some((d) => d.namespace === targetNamespace)) {
      dependents.push(marketEntry?.name ? `${marketEntry.name} (${ns})` : ns);
    }
  }
  return dependents;
}

function buildMarketInstallSpec(resolved, versionInfo = null, targetDirOverride = null) {
  const ver = versionInfo || resolved.latest;
  const asset = ver.asset || resolved.latest.asset;
  const installedMap = getMarketInstalledMap();
  const local = installedMap.get(resolved.namespace);
  let targetDir = targetDirOverride;
  if (targetDir === null || targetDir === undefined) {
    if (local && !local.is_source && typeof local.parent_dir === 'string') {
      targetDir = local.parent_dir;
    } else {
      const configuredDefault = state.market.config?.default_target_dir || '';
      const validFolders = new Set(['', ...(state.opk.inventory?.folders || state.market.runtime?.folders || []).map((f) => f.path)]);
      targetDir = validFolders.has(configuredDefault) ? configuredDefault : opkPreset(state.opk);
    }
  }
  const dependencies = ver.dependencies || resolved.latest.dependencies;
  const marketMeta = {
    schema_version: 1,
    source_id: resolved.source_id,
    source_name: resolved.source_name || '',
    namespace: resolved.namespace,
    name: resolved.name,
    version: ver.version,
    svn: Number.isInteger(ver.svn) ? ver.svn : 0,
    tag: ver.tag,
    channel: ver.channel || 'stable',
    sha256: asset.sha256,
    size: asset.size,
    asset_name: asset.filename || `${resolved.namespace}.opk`,
    min_olivos_svn: ver.min_olivos_svn ?? resolved.latest.min_olivos_svn ?? 0,
    max_olivos_svn: ver.max_olivos_svn ?? resolved.latest.max_olivos_svn ?? null,
    compatible_svn: ver.compatible_svn ?? resolved.latest.compatible_svn ?? null,
    dependencies,
    has_binaries: Boolean(resolved.latest?.audit?.has_binaries),
  };
  return {
    source_id: resolved.source_id,
    namespace: resolved.namespace,
    name: resolved.name,
    tag: ver.tag,
    version: ver.version,
    svn: marketMeta.svn,
    target_dir: targetDir,
    sha256: asset.sha256,
    size: asset.size,
    asset,
    market_meta: marketMeta,
  };
}

function clearMarketDetails(m) {
  ++m.detailRequestSeq;
  m.detailCache.clear();
  m.detailLoading = false;
  m.detailError = '';
  ++m.bundleRequestSeq;
  m.bundleDetailCache.clear();
  m.bundleLoading = false;
  m.bundleError = '';
}

function applyMarketConfig(res) {
  const m = state.market;
  if (m.config && JSON.stringify(m.config.sources) !== JSON.stringify(res.config.sources)) {
    // 同一源 ID 也可能换地址。新目录加载失败时不能继续展示旧源的下载入口。
    ++m.requestSeq;
    m.catalog = null;
    m.initialized = false;
    m.loading = false;
    m.filters.sourceId = '';
    m.selectedSourceByPlugin.clear();
    m.selectedSourceByBundle.clear();
    m.downloadingBundles.clear();
    m.frontendProbeExpiresAt = 0;
    clearMarketDetails(m);
    renderMarketPage();
  }
  m.config = res.config;
  m.persistedConfig = res.persisted_config;
  m.configRevision = res.revision;
  m.overrides = res.overrides || {};
  m.configError = res.config_error || null;
  m.selectedSourceByPlugin = new Map(Object.entries(res.config.source_preferences || {}));
}

async function persistMarketSourcePreferences() {
  const m = state.market;
  if (!m.persistedConfig || !m.configRevision) return;
  const updated = clone(m.persistedConfig);
  updated.source_preferences = Object.fromEntries(m.selectedSourceByPlugin);
  const saved = await api('/api/plugins/market/config', {
    method: 'PUT',
    body: { revision: m.configRevision, config: updated },
  });
  applyMarketConfig(saved);
}

async function loadMarketConfig() {
  const res = await api('/api/plugins/market/config');
  applyMarketConfig(res);
  return res;
}

async function loadMarketRuntime() {
  const res = await api('/api/plugins/market/runtime');
  state.market.runtime = res;
  return res;
}

function marketTaskFinished(task) {
  return task?.status === 'done' || task?.status === 'failed' || task?.status === 'cancelled';
}

function activeMarketTaskForPlugin(namespace, tag = '') {
  return [...state.market.tasks.values()].find((task) =>
    !marketTaskFinished(task) && task.namespace === namespace && (!tag || task.tag === tag));
}

// 提交、取消和重连的 HTTP 回包都可能晚于同一任务的 WS 通知。
function mergeMarketTaskSnapshot(task, previous, retrySpec) {
  const m = state.market;
  if (m.clearedTaskIds.has(task.task_id)) return false;
  const current = m.tasks.get(task.task_id);
  const keepCurrent = marketTaskFinished(current) || (current !== previous && !marketTaskFinished(task));
  const merged = keepCurrent ? { ...task, ...current } : { ...current, ...task };
  if (retrySpec) merged.retry_spec = retrySpec;
  merged.mode = 'backend';
  m.tasks.set(task.task_id, merged);
  return !keepCurrent && task.status === 'done' && task.upload_id && !state.opk.uploads.has(task.upload_id);
}

async function recoverMarketTasks() {
  if (!state.token) return;
  const previous = new Map(state.market.tasks);
  const res = await api('/api/plugins/market/tasks');
  let newlyStaged = false;
  for (const task of res.tasks || []) {
    if (mergeMarketTaskSnapshot(task, previous.get(task.task_id))) newlyStaged = true;
  }
  if (newlyStaged) await loadOpkFiles();
  renderMarketTasksPanel();
}

function marketFrontendTimeoutSeconds() {
  const value = Number(state.market.config?.frontend_network?.timeout_seconds);
  if (Number.isFinite(value) && value >= 1 && value <= 300) return value;
  return 30;
}

function marketUrlOrigin(value) {
  const url = safeMarketHttpsUrl(value);
  if (!url) return '';
  try {
    return new URL(url).origin;
  } catch {
    return '';
  }
}

function isMarketPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function decodeMarketUtf8(bytes) {
  if (typeof TextDecoder !== 'undefined') return new TextDecoder('utf-8').decode(bytes);
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  try {
    return decodeURIComponent(escape(binary));
  } catch {
    return binary;
  }
}

function marketUtf8ByteLength(text) {
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(text).byteLength;
  return unescape(encodeURIComponent(text)).length;
}

function marketFormatError(message = t('market_invalid_source_data')) {
  const error = new Error(message);
  error.marketErrorKind = 'format';
  return error;
}

async function readMarketJsonPayload(response, limit) {
  if (response?.body && typeof response.body.getReader === 'function') {
    const chunks = [];
    try {
      await readMarketBody(response, limit, (chunk) => chunks.push(chunk));
    } catch (err) {
      if (err instanceof RangeError) throw marketFormatError();
      throw err;
    }
    let total = 0;
    for (const chunk of chunks) total += chunk.byteLength;
    const merged = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      merged.set(chunk, offset);
      offset += chunk.byteLength;
    }
    try {
      return JSON.parse(decodeMarketUtf8(merged));
    } catch {
      throw marketFormatError();
    }
  }
  if (typeof response?.text === 'function') {
    const text = await response.text();
    if (marketUtf8ByteLength(text) > limit) throw marketFormatError();
    try {
      return JSON.parse(text);
    } catch {
      throw marketFormatError();
    }
  }
  if (typeof response?.json === 'function') {
    const data = await response.json();
    if (marketUtf8ByteLength(JSON.stringify(data ?? null)) > limit) throw marketFormatError();
    return data;
  }
  throw marketFormatError();
}

async function fetchMarketJsonFrontend(url, timeoutSeconds = marketFrontendTimeoutSeconds(), maxBytes = MARKET_MAX_INDEX_BYTES) {
  const safeUrl = safeMarketHttpsUrl(url);
  if (!safeUrl) throw marketFormatError(t('market_invalid_source_url'));
  const timeout = Math.max(1, Math.min(300, Number(timeoutSeconds) || 30));
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    try {
      controller?.abort();
    } catch {
      // 忽略中断异常
    }
  }, timeout * 1000);
  try {
    let response;
    try {
      response = await fetch(safeUrl, {
        method: 'GET',
        credentials: 'omit',
        cache: 'no-store',
        headers: { Accept: 'application/json' },
        ...(controller ? { signal: controller.signal } : {}),
      });
    } catch (err) {
      const aborted = timedOut || err?.name === 'AbortError';
      const error = new Error(
        aborted
          ? t('market_frontend_timeout_error', { 0: timeout })
          : (err?.message || 'CORS / Network error'),
      );
      error.marketErrorKind = aborted ? 'timeout' : 'network';
      throw error;
    }
    const finalUrl = (typeof response?.url === 'string' && response.url) ? response.url : safeUrl;
    if (!response?.ok) {
      try {
        await response?.body?.cancel?.();
      } catch {
        // 忽略释放响应体异常
      }
      const error = new Error(`HTTP ${response?.status ?? 0}`);
      error.marketErrorKind = 'http';
      error.status = response?.status ?? 0;
      throw error;
    }
    let body;
    try {
      body = await readMarketJsonPayload(response, maxBytes);
    } catch (err) {
      if (err?.marketErrorKind) throw err;
      const aborted = timedOut || err?.name === 'AbortError';
      if (aborted) {
        const error = new Error(t('market_frontend_timeout_error', { 0: timeout }));
        error.marketErrorKind = 'timeout';
        throw error;
      }
      const error = new Error(err?.message || t('market_invalid_source_data'));
      error.marketErrorKind = err instanceof RangeError ? 'format' : 'network';
      throw error;
    }
    if (timedOut) {
      const error = new Error(t('market_frontend_timeout_error', { 0: timeout }));
      error.marketErrorKind = 'timeout';
      throw error;
    }
    return { body, finalUrl, candidateUrl: safeUrl };
  } finally {
    clearTimeout(timer);
  }
}

function marketSourceAllowedOrigins(source, originUrl) {
  const origins = new Set();
  for (const url of [source?.url, ...(source?.fallback_urls || []), originUrl]) {
    const origin = marketUrlOrigin(url);
    if (origin) origins.add(origin);
  }
  return origins;
}

async function fetchMarketSourceMirrorsDoc(source, originUrl, body, timeoutSeconds) {
  if (!isMarketPlainObject(body) || typeof body.mirrors_url !== 'string') return null;
  const mirrorsUrl = safeMarketHttpsUrl(body.mirrors_url);
  if (!mirrorsUrl) return null;
  if (!marketSourceAllowedOrigins(source, originUrl).has(marketUrlOrigin(mirrorsUrl))) return null;
  try {
    const result = await fetchMarketJsonFrontend(
      mirrorsUrl,
      Math.min(timeoutSeconds, 15),
      MARKET_MAX_MIRRORS_BYTES,
    );
    if (!isMarketPlainObject(result.body)) {
      return {
        ok: false,
        candidate_url: mirrorsUrl,
        final_url: result.finalUrl,
        error: t('market_invalid_source_data'),
      };
    }
    return {
      ok: true,
      candidate_url: mirrorsUrl,
      final_url: result.finalUrl,
      body: result.body,
    };
  } catch (err) {
    return {
      ok: false,
      candidate_url: mirrorsUrl,
      final_url: mirrorsUrl,
      error: err?.message || 'CORS / Network error',
    };
  }
}

async function fetchMarketSourceFrontend(source, timeoutSeconds = marketFrontendTimeoutSeconds(), mirrorsDoc = null) {
  const timeout = Math.max(1, Math.min(300, Number(timeoutSeconds) || 30));
  const rawUrls = [source?.url, ...(source?.fallback_urls || [])]
    .map((url) => safeMarketHttpsUrl(url))
    .filter((url, idx, arr) => url && arr.indexOf(url) === idx);
  const failures = [];
  for (const originUrl of rawUrls) {
    const asset = {
      origin_url: originUrl,
      direct_urls: [],
      allow_proxy_rewrite: Boolean(source?.allow_proxy_rewrite),
    };
    const candidates = assembleMarketFrontendCandidates(asset, mirrorsDoc, { ignoreDirectBreaker: true });
    for (const cand of candidates) {
      try {
        const result = await fetchMarketJsonFrontend(cand.url, timeout, MARKET_MAX_INDEX_BYTES);
        if (!isMarketPlainObject(result.body)) throw marketFormatError();
        const docMirrors = await fetchMarketSourceMirrorsDoc(
          source,
          originUrl,
          result.body,
          timeout,
        );
        clearFrontendNode(cand.breaker_key);
        const item = {
          source_id: source.id,
          origin_url: originUrl,
          candidate_url: cand.url,
          final_url: result.finalUrl,
          mirror_id: cand.mirror_id,
          ok: true,
          body: result.body,
          error: '',
        };
        if (docMirrors) item.mirrors_doc = docMirrors;
        return item;
      } catch (err) {
        if (cand.mirror_id !== 'direct' && !String(cand.mirror_id).startsWith('direct:')) {
          tripFrontendNode(cand.breaker_key);
        }
        const kind = err?.marketErrorKind || 'network';
        failures.push({
          host: cand.host,
          message: err?.message || 'CORS / Network error',
          kind,
        });
      }
    }
  }
  const details = failures.map((item) => `${item.host}: ${item.message}`).join('; ');
  const name = source?.name || source?.id || '';
  const fallbackDetail = details || 'CORS / Network error';
  const corsLike = failures.some((item) => item.kind === 'network' || item.kind === 'timeout');
  const message = corsLike
    ? t('market_frontend_source_failed_cors', { 0: name, 1: fallbackDetail })
    : t('market_frontend_source_failed', { 0: name, 1: fallbackDetail });
  return {
    source_id: source?.id || '',
    origin_url: rawUrls[0] || source?.url || '',
    candidate_url: '',
    final_url: '',
    mirror_id: '',
    ok: false,
    error: message,
  };
}

function applyLoadedMarketCatalog(catalog, { refresh = false } = {}) {
  const m = state.market;
  if (catalog?.mirrors) m.cacheMirrors = catalog.mirrors;
  m.catalog = catalog;
  m.lastCheckedAt = Date.now();
  m.error = '';
  m.errorDetails = [];
  m.initialized = true;
  clearMarketDetails(m);
  if (m.view === 'detail' && m.detailNamespace) {
    loadMarketDetail(m.detailNamespace, m.detailSourceId, { force: refresh }).catch(notifyError);
  } else if (m.view === 'bundle' && m.bundleId) {
    loadMarketBundleDetail(m.bundleId, m.bundleSourceId, { force: refresh }).catch(notifyError);
  }
}

function formatMarketSourceError(err) {
  if (typeof err === 'string') return err.trim();
  if (!err || typeof err !== 'object') return '';
  const detail = typeof err.error === 'string' ? err.error.trim() : '';
  const label = typeof err.source_name === 'string' && err.source_name.trim()
    ? err.source_name.trim()
    : (typeof err.source_id === 'string' ? err.source_id.trim() : '');
  if (label && detail) return `${label}: ${detail}`;
  return detail || label;
}

function extractMarketErrorDetails(error) {
  const raw = Array.isArray(error?.data?.errors) ? error.data.errors : [];
  const details = [];
  for (const item of raw) {
    const formatted = formatMarketSourceError(item);
    if (formatted && !details.includes(formatted)) details.push(formatted);
  }
  return details;
}

async function loadMarketCatalog({ refresh = false, silent = false } = {}) {
  if (currentMarketDownloadMode() === 'frontend') {
    return loadMarketCatalogFrontend({ refresh, silent });
  }
  return loadMarketCatalogBackend({ refresh, silent });
}

async function loadMarketCatalogBackend({ refresh = false, silent = false } = {}) {
  const m = state.market;
  const seq = ++m.requestSeq;
  if (!silent || !m.catalog) {
    m.loading = true;
    m.error = '';
    m.errorDetails = [];
    renderMarketPage();
  }
  try {
    const query = refresh ? '?refresh=1' : '';
    const [catalog] = await Promise.all([
      api(`/api/plugins/market/catalog${query}`),
      loadMarketRuntime().catch(() => null),
    ]);
    if (seq !== m.requestSeq) return false;
    applyLoadedMarketCatalog(catalog, { refresh });
    return true;
  } catch (error) {
    if (seq === m.requestSeq && !error.authHandled && !error.authObsolete) {
      m.error = error.message || t('market_load_failed');
      m.errorDetails = extractMarketErrorDetails(error);
      if (silent && m.catalog) notifyError(error);
    }
    return false;
  } finally {
    if (seq === m.requestSeq) {
      m.loading = false;
      renderMarketPage();
    }
  }
}

async function loadMarketCatalogFrontend({ refresh = false, silent = false } = {}) {
  const m = state.market;
  const seq = ++m.requestSeq;
  if (!silent || !m.catalog) {
    m.loading = true;
    m.error = '';
    m.errorDetails = [];
    renderMarketPage();
  }
  try {
    const [cache] = await Promise.all([
      api('/api/plugins/market/catalog/cache'),
      loadMarketRuntime().catch(() => null),
    ]);
    if (seq !== m.requestSeq) return false;
    if (cache?.mirrors) m.cacheMirrors = cache.mirrors;
    let catalog = null;
    const sources = Array.isArray(cache?.sources) ? cache.sources : [];
    if (!refresh && cache?.fresh && cache?.catalog) {
      catalog = cache.catalog;
    } else {
      const needIds = refresh ? sources.map((source) => source.id) : (cache?.needs_fetch || []);
      const targets = sources.filter((source) => needIds.includes(source.id));
      if (!targets.length) {
        catalog = cache?.catalog || await api('/api/plugins/market/catalog/ingest', {
          method: 'POST',
          body: { refresh: Boolean(refresh), sources: [] },
        });
      } else {
        const timeout = marketFrontendTimeoutSeconds();
        const fetched = await Promise.all(targets.map((source) => (
          fetchMarketSourceFrontend(source, timeout, cache?.mirrors || m.cacheMirrors)
        )));
        if (seq !== m.requestSeq) return false;
        catalog = await api('/api/plugins/market/catalog/ingest', {
          method: 'POST',
          body: { refresh: Boolean(refresh), sources: fetched },
        });
      }
    }
    if (seq !== m.requestSeq) return false;
    if (!catalog) throw new Error(t('market_load_failed'));
    applyLoadedMarketCatalog(catalog, { refresh });
    return true;
  } catch (error) {
    if (seq === m.requestSeq && !error.authHandled && !error.authObsolete) {
      m.error = error.message || t('market_load_failed');
      m.errorDetails = extractMarketErrorDetails(error);
      if (silent && m.catalog) notifyError(error);
    }
    return false;
  } finally {
    if (seq === m.requestSeq) {
      m.loading = false;
      renderMarketPage();
    }
  }
}

async function loadMarketDetail(namespace, sourceId = '', { force = false } = {}) {
  const m = state.market;
  const plugin = findMarketPluginByNamespace(namespace, sourceId);
  if (!plugin) return null;
  const effSourceId = plugin.source_id;
  const cacheKey = `${effSourceId}:${namespace}`;
  m.detailNamespace = namespace;
  m.detailSourceId = effSourceId;
  const reqId = ++m.detailRequestSeq;
  if (!force && m.detailCache.has(cacheKey)) {
    m.detailLoading = false;
    m.detailError = '';
    renderMarketDetailView();
    return m.detailCache.get(cacheKey);
  }
  m.detailLoading = true;
  m.detailError = '';
  renderMarketDetailView();
  try {
    let detail;
    if (currentMarketDownloadMode() === 'frontend') {
      const detailUrl = safeMarketHttpsUrl(plugin.detail_url);
      if (!detailUrl) throw new Error(t('market_detail_url_missing'));
      const result = await fetchMarketJsonFrontend(
        detailUrl,
        marketFrontendTimeoutSeconds(),
        MARKET_MAX_DETAIL_BYTES,
      );
      if (!isMarketPlainObject(result.body)) throw marketFormatError();
      detail = await api('/api/plugins/market/plugin/ingest', {
        method: 'POST',
        body: {
          namespace,
          source_id: effSourceId,
          final_url: result.finalUrl,
          body: result.body,
        },
      });
    } else {
      const params = new URLSearchParams({ namespace, source_id: effSourceId });
      if (force) params.set('refresh', '1');
      detail = await api(`/api/plugins/market/plugin?${params.toString()}`);
    }
    if (reqId !== m.detailRequestSeq) return null;
    m.detailCache.set(cacheKey, detail);
    m.detailError = '';
    return detail;
  } catch (error) {
    if (reqId === m.detailRequestSeq && !error.authHandled && !error.authObsolete) {
      m.detailError = error.message || t('market_detail_load_failed');
    }
    return null;
  } finally {
    if (reqId === m.detailRequestSeq) {
      m.detailLoading = false;
      renderMarketDetailView();
    }
  }
}

async function loadMarketBundleDetail(bundleId, sourceId = '', { force = false } = {}) {
  const m = state.market;
  const bundle = findMarketBundleById(bundleId, sourceId);
  if (!bundle) {
    m.bundleId = bundleId;
    m.bundleSourceId = sourceId;
    m.bundleLoading = false;
    m.bundleError = '';
    renderMarketBundleDetailView();
    return null;
  }
  const effSourceId = bundle.source_id;
  const cacheKey = `${effSourceId}:${bundleId}`;
  m.bundleId = bundleId;
  m.bundleSourceId = effSourceId;
  const reqId = ++m.bundleRequestSeq;
  if (!bundle.detail_url) {
    m.bundleLoading = false;
    m.bundleError = '';
    renderMarketBundleDetailView();
    return null;
  }
  if (!force && m.bundleDetailCache.has(cacheKey)) {
    m.bundleLoading = false;
    m.bundleError = '';
    renderMarketBundleDetailView();
    return m.bundleDetailCache.get(cacheKey);
  }
  m.bundleLoading = true;
  m.bundleError = '';
  renderMarketBundleDetailView();
  try {
    let detail;
    if (currentMarketDownloadMode() === 'frontend') {
      const detailUrl = safeMarketHttpsUrl(bundle.detail_url);
      if (!detailUrl) throw new Error(t('market_detail_url_missing'));
      const result = await fetchMarketJsonFrontend(
        detailUrl,
        marketFrontendTimeoutSeconds(),
        MARKET_MAX_DETAIL_BYTES,
      );
      if (!isMarketPlainObject(result.body)) throw marketFormatError();
      detail = await api('/api/plugins/market/bundle/ingest', {
        method: 'POST',
        body: {
          bundle_id: bundleId,
          source_id: effSourceId,
          final_url: result.finalUrl,
          body: result.body,
        },
      });
    } else {
      const params = new URLSearchParams({ bundle_id: bundleId });
      if (effSourceId) params.set('source_id', effSourceId);
      if (force) params.set('refresh', '1');
      detail = await api(`/api/plugins/market/bundle?${params.toString()}`);
    }
    if (reqId !== m.bundleRequestSeq) return null;
    m.bundleDetailCache.set(cacheKey, detail);
    m.bundleError = '';
    return detail;
  } catch (error) {
    if (reqId === m.bundleRequestSeq && !error.authHandled && !error.authObsolete) {
      m.bundleError = error.message || t('market_bundle_load_failed');
    }
    return null;
  } finally {
    if (reqId === m.bundleRequestSeq) {
      m.bundleLoading = false;
      renderMarketBundleDetailView();
    }
  }
}

function startMarketTimers() {
  if (state.market.pollTimer) return;
  state.market.pollTimer = setInterval(() => {
    if (
      state.token &&
      state.page === 'plugins' &&
      state.pluginTab === 'market' &&
      document.visibilityState === 'visible' &&
      !state.market.loading
    ) {
      loadMarketCatalog({ refresh: false, silent: true }).catch(notifyError);
    }
  }, MARKET_POLL_INTERVAL_MS);
}

document.addEventListener('visibilitychange', () => {
  if (
    document.visibilityState === 'visible' &&
    state.token &&
    state.page === 'plugins' &&
    state.pluginTab === 'market' &&
    state.market.initialized &&
    !state.market.loading &&
    Date.now() - state.market.lastCheckedAt >= MARKET_VISIBILITY_STALE_MS
  ) {
    loadMarketCatalog({ refresh: false, silent: true }).catch(notifyError);
  }
});

async function openMarketTab() {
  startMarketTimers();
  if (!state.market.config) {
    await loadMarketConfig().catch(notifyError);
  }
  recoverMarketTasks().catch(notifyError);
  if (!state.market.catalog) {
    await loadMarketCatalog({ refresh: false });
  } else {
    await loadMarketRuntime().catch(() => null);
    renderMarketPage();
  }
}

async function readMarketBody(response, limit, consume) {
  if (!response.body) return 0;
  const reader = response.body.getReader();
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) return size;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      throw new RangeError('Response size exceeded declared limit');
    }
    consume(value, size - value.byteLength);
  }
}

async function probeMarketMirrorsFrontend() {
  const market = state.market;
  const probeCfg = state.market.catalog?.mirrors?.probe;
  const mirrors = (state.market.catalog?.mirrors?.mirrors || []).filter(
    (m) => m.enabled !== false && m.cors_hint !== 'blocked',
  );
  if (!probeCfg || !mirrors.length) return {};
  const targetUrl = probeCfg.github_raw_target || probeCfg.github_release_target;
  const expectedSha = (probeCfg.expected_sha256 || '').toLowerCase();
  const timeoutMs = Number(probeCfg.timeout_ms) || 4000;
  const maxBytes = Number(probeCfg.max_bytes) || 4096;
  const testedAt = new Date().toISOString();

  const tasks = mirrors.map(async (mirror) => {
    const url = rewriteMarketUrl(targetUrl, mirror);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const started = performance.now();
    try {
      const resp = await fetch(url, {
        method: 'GET',
        credentials: 'omit',
        cache: 'no-store',
        signal: controller.signal,
      });
      if (!resp.ok) {
        await resp.body?.cancel();
        return [mirror.id, { id: mirror.id, name: mirror.name, ok: false, rtt_ms: null, error: `HTTP ${resp.status}`, tested_at: testedAt }];
      }
      const buf = expectedSha ? new Uint8Array(maxBytes) : null;
      const size = await readMarketBody(resp, maxBytes, (chunk, offset) => {
        buf?.set(chunk, offset);
      });
      const rtt = Math.round((performance.now() - started) * 10) / 10;
      if (expectedSha) {
        const sha = await computeSha256Hex(buf.subarray(0, size));
        if (sha !== expectedSha) {
          return [mirror.id, { id: mirror.id, name: mirror.name, ok: false, rtt_ms: null, error: 'SHA-256 mismatch', tested_at: testedAt }];
        }
      }
      market.frontendBreaker.delete('mirror:' + mirror.id);
      return [mirror.id, { id: mirror.id, name: mirror.name, ok: true, rtt_ms: rtt, error: null, tested_at: testedAt }];
    } catch (err) {
      const msg = err?.name === 'AbortError' ? 'Timeout' : (err?.message || 'CORS / Network error');
      return [mirror.id, { id: mirror.id, name: mirror.name, ok: false, rtt_ms: null, error: msg, tested_at: testedAt }];
    } finally {
      clearTimeout(timer);
    }
  });
  const pairs = await Promise.all(tasks);
  const map = Object.fromEntries(pairs);
  market.frontendProbes = map;
  market.frontendProbeExpiresAt = Date.now() + MARKET_PROBE_CACHE_MS;
  return map;
}

async function runMarketProbeAction(mode = currentMarketDownloadMode()) {
  if (state.market.probing) return;
  state.market.probing = true;
  renderMarketTopbar();
  if ($('plugin-market-settings-dialog')?.open) renderMarketProbeResultsInDialog();
  try {
    if (mode === 'frontend') {
      await probeMarketMirrorsFrontend();
    } else {
      const res = await api('/api/plugins/market/mirrors/probe', { method: 'POST', body: {} });
      if (state.market.catalog?.mirrors) {
        const byId = Object.fromEntries((res.results || []).map((r) => [r.id, r]));
        for (const m of state.market.catalog.mirrors.mirrors || []) {
          if (byId[m.id]) m.probe_result = byId[m.id];
        }
        state.market.catalog.mirrors.tested_at = res.tested_at;
      }
    }
    notify(t('market_probe_completed'), { kind: 'success' });
  } finally {
    state.market.probing = false;
    renderMarketTopbar();
    if ($('plugin-market-settings-dialog')?.open) renderMarketProbeResultsInDialog();
  }
}

async function setMarketDownloadMode(mode) {
  if (!['frontend', 'backend'].includes(mode)) return;
  if (state.market.overrides?.download_mode) {
    notify(t('market_mode_overridden_by_env'), { kind: 'warning' });
    return;
  }
  if (!state.market.config) await loadMarketConfig();
  if (state.market.config?.download_mode === mode) return;
  if (!state.market.configRevision) {
    state.market.config = { ...(state.market.config || {}), download_mode: mode };
    renderMarketTopbar();
    return;
  }
  const updated = { ...clone(state.market.persistedConfig || state.market.config), download_mode: mode };
  const saved = await api('/api/plugins/market/config', {
    method: 'PUT',
    body: { revision: state.market.configRevision, config: updated },
  });
  applyMarketConfig(saved);
  renderMarketTopbar();
}

async function switchMirrorStrategyAndRetry(strategy, specs, forceMode = null) {
  if (state.market.configRevision && state.market.persistedConfig) {
    const updated = clone(state.market.persistedConfig);
    updated.mirror = { ...(updated.mirror || {}), strategy };
    const saved = await api('/api/plugins/market/config', {
      method: 'PUT',
      body: { revision: state.market.configRevision, config: updated },
    });
    applyMarketConfig(saved);
  } else if (state.market.config) {
    state.market.config.mirror = { ...(state.market.config.mirror || {}), strategy };
  }
  renderMarketTopbar();
  await executeMarketInstallSpecs(specs, { forceMode });
}

function parseContentRangeHeader(headerValue) {
  if (typeof headerValue !== 'string') return null;
  const match = headerValue.trim().match(/^bytes\s+(\d+)-(\d+)\/(\d+|\*)$/i);
  if (!match || match[3] === '*') return null;
  return {
    start: Number(match[1]),
    end: Number(match[2]),
    total: Number(match[3]),
  };
}

async function runFrontendMarketDownload(spec) {
  const taskId = `fe-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
  const controller = new AbortController();
  state.market.frontendControllers.set(taskId, controller);

  const task = {
    task_id: taskId,
    mode: 'frontend',
    source_id: spec.source_id,
    namespace: spec.namespace,
    name: spec.name,
    tag: spec.tag,
    version: spec.version,
    svn: spec.svn,
    target_dir: spec.target_dir,
    status: 'downloading',
    downloaded: 0,
    total: spec.size,
    percent: 0,
    speed_bps: 0,
    mirror_id: '',
    resumed_from: 0,
    upload_id: null,
    stage_summary: null,
    error: null,
    cancelled: false,
    attempts: [],
    retry_spec: spec,
  };
  state.market.tasks.set(taskId, task);
  if (state.page === 'plugins') renderMarketPage();
  else renderMarketTasksPanel();

  if (
    Date.now() >= state.market.frontendProbeExpiresAt &&
    (state.market.config?.mirror?.strategy || 'auto') === 'auto' &&
    spec.asset?.allow_proxy_rewrite
  ) {
    await probeMarketMirrorsFrontend().catch(() => {});
  }

  let bytes;
  let receivedBytes = 0;
  const expectedSize = spec.size;
  const expectedSha = spec.sha256;

  try {
    if (expectedSize <= 0 || expectedSize > MARKET_MAX_FILE_BYTES) {
      throw new Error(t('the_uploaded_file_exceeds_the_single_file_or'));
    }

    for (let round = 0; round < 2; round += 1) {
      if (controller.signal.aborted) break;
      const candidates = assembleMarketFrontendCandidates(spec.asset);
      if (!candidates.length) break;
      let checksumFailed = false;

      for (const cand of candidates) {
        if (controller.signal.aborted) break;
        task.mirror_id = cand.mirror_id;
        let retried416 = false;
        let retriedFull = false;

        while (true) {
          const headers = receivedBytes > 0 ? { Range: `bytes=${receivedBytes}-` } : {};
          let resp;
          try {
            resp = await fetch(cand.url, {
              method: 'GET',
              credentials: 'omit',
              cache: 'no-store',
              headers,
              signal: controller.signal,
            });
          } catch (err) {
            if (controller.signal.aborted) break;
            tripFrontendNode(cand.breaker_key);
            task.attempts.push({ mirror_id: cand.mirror_id, host: cand.host, error: err?.message || 'Network/CORS error' });
            break;
          }

          if (receivedBytes > 0 && resp.status === 416 && !retried416) {
            await resp.body?.cancel();
            receivedBytes = 0;
            task.resumed_from = 0;
            retried416 = true;
            continue;
          }

          if (receivedBytes > 0 && resp.status === 206) {
            const cr = parseContentRangeHeader(resp.headers?.get?.('Content-Range') || '');
            if (!cr || cr.start !== receivedBytes || cr.total !== expectedSize || cr.end !== expectedSize - 1) {
              await resp.body?.cancel();
              tripFrontendNode(cand.breaker_key);
              task.attempts.push({ mirror_id: cand.mirror_id, host: cand.host, error: 'Invalid Content-Range' });
              break;
            }
            task.resumed_from = receivedBytes;
          } else if (resp.status === 200) {
            receivedBytes = 0;
            task.resumed_from = 0;
          } else {
            await resp.body?.cancel();
            if (resp.status !== 404) tripFrontendNode(cand.breaker_key);
            task.attempts.push({ mirror_id: cand.mirror_id, host: cand.host, error: `HTTP ${resp.status}` });
            break;
          }

          const startedAt = performance.now();
          const baseBytes = receivedBytes;
          let lastRender = startedAt;
          bytes ??= new Uint8Array(expectedSize);
          try {
            await readMarketBody(resp, expectedSize - baseBytes, (chunk) => {
              bytes.set(chunk, receivedBytes);
              receivedBytes += chunk.byteLength;
              const now = performance.now();
              task.downloaded = receivedBytes;
              task.percent = Math.floor((receivedBytes * 100) / expectedSize);
              task.speed_bps = Math.floor((receivedBytes - baseBytes) * 1000 / Math.max(1, now - startedAt));
              if (receivedBytes === expectedSize || now - lastRender >= 120) {
                renderMarketTasksPanel();
                lastRender = now;
              }
            });
          } catch (err) {
            if (controller.signal.aborted) break;
            tripFrontendNode(cand.breaker_key);
            task.attempts.push({ mirror_id: cand.mirror_id, host: cand.host, error: err?.message || 'Stream interrupted' });
            if (receivedBytes === expectedSize || err instanceof RangeError) receivedBytes = 0;
            break;
          }

          if (controller.signal.aborted) break;
          if (receivedBytes < expectedSize) {
            tripFrontendNode(cand.breaker_key);
            task.attempts.push({
              mirror_id: cand.mirror_id,
              host: cand.host,
              error: `Incomplete (${receivedBytes}/${expectedSize})`,
            });
            break;
          }

          const actualSha = await computeSha256Hex(bytes);
          if (controller.signal.aborted) break;
          if (actualSha !== expectedSha) {
            receivedBytes = 0;
            task.resumed_from = 0;
            // 前缀来自上一个节点；先完整下载一次，不能直接熔断提供后缀的节点。
            if (baseBytes && !retriedFull) {
              retriedFull = true;
              continue;
            }
            tripFrontendNode(cand.breaker_key);
            task.attempts.push({ mirror_id: cand.mirror_id, host: cand.host, error: 'SHA-256 verification failed' });
            checksumFailed = true;
            break;
          }

          clearFrontendNode(cand.breaker_key);
          task.status = 'staging';
          task.speed_bps = 0;
          renderMarketTasksPanel();

          const filename = spec.market_meta.asset_name;
          const blob = new Blob([bytes], { type: 'application/octet-stream' });
          const form = new FormData();
          form.append('file', blob, filename);
          form.append('target_dir', spec.target_dir || '');
          form.append('source', 'market');
          form.append('market_meta', JSON.stringify(spec.market_meta));

          const summary = await api(opkStagePath, { method: 'POST', body: form, signal: controller.signal });
          if (controller.signal.aborted) return null;
          state.opk.uploads.set(summary.upload_id, { summary, target: summary.target_dir });
          invalidateOpkPlan(state.opk);
          task.status = 'done';
          task.upload_id = summary.upload_id;
          task.stage_summary = summary;
          task.percent = 100;
          renderMarketTasksPanel();
          await loadOpkFiles();
          return summary;
        }
        if (checksumFailed) break;
      }
      if (!checksumFailed) break;
    }

    if (controller.signal.aborted) {
      task.status = 'cancelled';
      task.cancelled = true;
      task.error = t('market_download_cancelled');
      renderMarketTasksPanel();
      return null;
    }
    const detail = task.attempts.map((a) => `${a.host}: ${a.error}`).join('; ');
    throw new Error(detail ? t('market_all_candidates_failed_detail', { 0: detail }) : t('market_no_candidates_available'));
  } catch (error) {
    if (!controller.signal.aborted) {
      task.status = 'failed';
      task.speed_bps = 0;
      task.error = error.message || t('operation_failed');
      renderMarketTasksPanel();
    }
    return null;
  } finally {
    state.market.frontendControllers.delete(taskId);
    if (state.page === 'plugins') renderMarketPage();
  }
}

function isChineseMarketLocale() {
  return (window.OlivOSI18N?.getLanguage?.() || locale()).toLowerCase().startsWith('zh');
}

function marketListSeparator() {
  return isChineseMarketLocale() ? '、' : ', ';
}

function marketClauseSeparator() {
  return isChineseMarketLocale() ? '；' : '; ';
}

function formatMarketParenthetical(label, detail) {
  if (!detail) return label;
  return isChineseMarketLocale() ? `${label}（${detail}）` : `${label} (${detail})`;
}

async function runBackendMarketDownload(specs, { toleratePartialFailure = false } = {}) {
  const byNs = new Map(specs.map((s) => [`${s.namespace}:${s.tag}`, s]));
  const market = state.market;
  const allTasks = [];
  const queued = [];
  const alreadyStaged = [];
  const failed = [];
  let lastRes = null;
  let lastError = null;
  try {
    for (let start = 0; start < specs.length; start += 32) {
      const chunk = specs.slice(start, start + 32);
      const payload = chunk.length === 1
        ? {
          source_id: chunk[0].source_id,
          namespace: chunk[0].namespace,
          tag: chunk[0].tag,
          version: chunk[0].version,
          svn: chunk[0].svn,
          target_dir: chunk[0].target_dir,
          sha256: chunk[0].sha256,
          size: chunk[0].size,
          market_meta: chunk[0].market_meta,
        }
        : {
          items: chunk.map((s) => ({
            source_id: s.source_id,
            namespace: s.namespace,
            tag: s.tag,
            version: s.version,
            svn: s.svn,
            target_dir: s.target_dir,
            sha256: s.sha256,
            size: s.size,
            market_meta: s.market_meta,
          })),
        };
      let res;
      try {
        res = await api('/api/plugins/market/install', { method: 'POST', body: payload });
      } catch (error) {
        if (market !== state.market) {
          return { ok: false, tasks: allTasks, queued, alreadyStaged, failed: specs.slice(start), error };
        }
        if (!toleratePartialFailure || error?.authHandled || error?.authObsolete) {
          throw error;
        }
        lastError = error;
        failed.push(...specs.slice(start));
        break;
      }
      if (market !== state.market) {
        return { ok: false, tasks: allTasks, queued, alreadyStaged, failed: specs.slice(start), error: null };
      }
      lastRes = res;
      const doneKeys = new Set();
      let newlyStagedFromBackend = false;
      for (const task of res.tasks || []) {
        const spec = byNs.get(`${task.namespace}:${task.tag}`) || chunk[0];
        if (mergeMarketTaskSnapshot(task, undefined, spec)) newlyStagedFromBackend = true;
        allTasks.push(task);
        if (task.status === 'done' && task.upload_id) {
          doneKeys.add(`${task.namespace}:${task.tag}`);
          const summary = task.stage_summary || {
            upload_id: task.upload_id,
            namespace: task.namespace,
            name: task.name || spec?.name || task.namespace,
            sha256: spec?.sha256 || '',
          };
          alreadyStaged.push(summary);
          if (!state.opk.uploads.has(task.upload_id)) {
            state.opk.uploads.set(task.upload_id, { summary, target: summary.target_dir || spec?.target_dir || '' });
          }
        }
      }
      for (const spec of chunk) {
        if (!doneKeys.has(`${spec.namespace}:${spec.tag}`)) queued.push(spec);
      }
      if (newlyStagedFromBackend) await loadOpkFiles();
    }
  } finally {
    if (market === state.market && (allTasks.length || !lastError)) {
      renderMarketTasksPanel();
      if (state.page === 'plugins') renderMarketPage();
    }
  }
  return lastRes
    ? { ...lastRes, ok: !lastError, tasks: allTasks, queued, alreadyStaged, failed, error: lastError }
    : { ok: !lastError, tasks: [], queued, alreadyStaged, failed, error: lastError };
}

function scrollToMarketPendingChanges() {
  const target = $('market-workbench');
  if (!target) return;
  target.scrollIntoView({ block: 'start', behavior: 'smooth' });
}

async function executeMarketInstallSpecs(specs, {
  forceMode = null,
  silentSummary = false,
  toleratePartialFailure = false,
} = {}) {
  const mode = forceMode || currentMarketDownloadMode();
  if (!specs.length) return { mode, pending: [], queued: [], existing: [], results: [], failed: [], tasks: [] };
  const seen = new Set();
  const pending = [];
  const existing = [];
  for (const spec of specs) {
    const key = `${spec.namespace}:${spec.tag}:${spec.sha256}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const staged = findStagedUploadForSpec(spec);
    if (staged) {
      existing.push(staged.summary);
      continue;
    }
    const active = [...state.market.tasks.values()].find((t) =>
      !marketTaskFinished(t) && t.namespace === spec.namespace && t.tag === spec.tag);
    if (active) continue;
    pending.push(spec);
  }
  if (!pending.length) {
    if (existing.length && !silentSummary) scrollToMarketPendingChanges();
    return { mode, pending: [], queued: [], existing, downloaded: [], results: [...existing], failed: [], tasks: [] };
  }
  if (mode === 'backend') {
    const res = await runBackendMarketDownload(pending, { toleratePartialFailure });
    const mergedExisting = [...existing, ...(res.alreadyStaged || [])];
    return {
      mode: 'backend',
      pending,
      queued: res.queued || [],
      existing: mergedExisting,
      downloaded: [],
      results: [...mergedExisting],
      failed: res.failed || [],
      tasks: res.tasks || [],
      error: res.error || null,
    };
  }
  const market = state.market;
  const downloaded = [];
  const results = [...existing];
  const failed = [];
  for (const spec of pending) {
    const staged = await runFrontendMarketDownload(spec);
    if (market !== state.market) {
      return { mode: 'frontend', pending, queued: [], existing, downloaded, results, failed, tasks: [] };
    }
    if (staged) {
      downloaded.push(staged);
      results.push(staged);
    } else {
      failed.push(spec);
    }
  }
  if (results.length) {
    if (!silentSummary) {
      const names = [...new Set(results.map((item) => item.name || item.namespace).filter(Boolean))]
        .join(marketListSeparator());
      notify(t('market_download_complete_pending_review', { 0: names }), { kind: 'success' });
    }
    renderMarketPage();
  }
  return { mode: 'frontend', pending, queued: [], existing, downloaded, results, failed, tasks: [] };
}

async function installMarketPluginVersion(resolved, versionInfo = null, { includeDeps = true } = {}) {
  if (!resolved || resolved.status === 'blocked') return;
  const localState = marketLocalPluginState(resolved);
  if (localState.isSource) {
    notify(t('a_source_plugin_with_the_same_namespace_already', { 0: localState.local.source_path || resolved.namespace }), {
      kind: 'warning',
    });
    return;
  }
  const ver = versionInfo || resolved.latest;
  const specs = [];
  if (includeDeps) {
    const { installable } = collectMarketDependencyChain(resolved, ver);
    for (const depItem of installable) {
      specs.push(buildMarketInstallSpec(depItem.plugin, depItem.versionInfo));
    }
  }
  specs.push(buildMarketInstallSpec(resolved, ver));
  await executeMarketInstallSpecs(specs);
}

async function installMarketNamespaces(namespaces, preferredSourceId = '') {
  if (!state.market.catalog) await loadMarketCatalog({ refresh: false });
  const specs = [];
  const seen = new Set();
  for (const ns of namespaces) {
    const plugin = findMarketPluginByNamespace(ns, preferredSourceId) || findMarketPluginByNamespace(ns);
    if (!plugin || plugin.status === 'blocked' || !hasValidMarketReleaseAsset(plugin.latest)) continue;
    const { installable } = collectMarketDependencyChain(plugin, plugin.latest);
    for (const dep of installable) {
      if (!seen.has(dep.plugin.namespace)) {
        seen.add(dep.plugin.namespace);
        specs.push(buildMarketInstallSpec(dep.plugin, dep.versionInfo));
      }
    }
    if (!seen.has(plugin.namespace)) {
      seen.add(plugin.namespace);
      specs.push(buildMarketInstallSpec(plugin, plugin.latest));
    }
  }
  await executeMarketInstallSpecs(specs);
}

async function installMarketBundle(rawBundle, detail = null) {
  if (!rawBundle) return { started: false, specs: [] };
  const market = state.market;
  const bundleId = rawBundle.bundle_id || '';
  if (bundleId && market.downloadingBundles.has(bundleId)) {
    notify(t('market_bundle_already_downloading', { 0: rawBundle.name || bundleId }), { kind: 'info' });
    return { started: false, specs: [], alreadyDownloading: true };
  }
  // 提前登记下载中状态，避免加载目录或连续点击触发并发重入。
  if (bundleId) market.downloadingBundles.add(bundleId);
  try {
    if (!market.catalog) {
      if (state.page === 'plugins') renderMarketPage();
      await loadMarketCatalog({ refresh: false });
    }
    if (market !== state.market) return { started: false, specs: [], aborted: true };

    const bundle = resolveMarketBundleVariant(rawBundle, rawBundle.source_id || '') || rawBundle;
    const bundleLabel = bundle.name || bundle.bundle_id;
    const cachedDetail = detail || market.bundleDetailCache.get(`${bundle.source_id}:${bundle.bundle_id}`) || null;
    const { members, counts } = evaluateMarketBundle(bundle, cachedDetail);

    const listSep = marketListSeparator();
    const clauseSep = marketClauseSeparator();

    const specs = [];
    const seenNs = new Set();
    const toDownloadNames = [];
    const skippedUpToDate = [];
    const skippedUnavailable = [];
    const unresolvableDeps = [];
    const seenUnresolvable = new Set();

    for (const member of members) {
      if (member.status === 'up_to_date') {
        skippedUpToDate.push(member.displayName);
        continue;
      }
      if (!member.downloadable || !member.plugin) {
        skippedUnavailable.push(formatMarketParenthetical(member.displayName, member.reason));
        continue;
      }
      const { installable, unresolvable } = collectMarketDependencyChain(member.plugin, member.plugin.latest);
      for (const item of unresolvable) {
        if (!item?.namespace || seenUnresolvable.has(item.namespace)) continue;
        seenUnresolvable.add(item.namespace);
        unresolvableDeps.push(formatMarketParenthetical(item.namespace, item.reason));
      }
      for (const dep of installable) {
        if (!seenNs.has(dep.plugin.namespace)) {
          seenNs.add(dep.plugin.namespace);
          specs.push(buildMarketInstallSpec(dep.plugin, dep.versionInfo));
          toDownloadNames.push(dep.plugin.name || dep.plugin.namespace);
        }
      }
      if (!seenNs.has(member.plugin.namespace)) {
        seenNs.add(member.plugin.namespace);
        specs.push(buildMarketInstallSpec(member.plugin, member.plugin.latest));
        toDownloadNames.push(member.displayName);
      }
    }

    if (!specs.length) {
      if (counts.total === 0) {
        notify(t('market_bundle_empty_members', { 0: bundleLabel }), { kind: 'warning' });
      } else if (skippedUnavailable.length && skippedUpToDate.length) {
        notify(t('market_bundle_none_downloadable_with_latest', {
          0: bundleLabel,
          1: skippedUpToDate.length,
          2: skippedUnavailable.join(listSep),
        }), { kind: 'warning' });
      } else if (skippedUnavailable.length) {
        notify(t('market_bundle_none_downloadable', {
          0: bundleLabel,
          1: skippedUnavailable.join(listSep),
        }), { kind: 'warning' });
      } else {
        notify(t('market_bundle_all_up_to_date', { 0: bundleLabel }), { kind: 'success' });
      }
      return { started: false, specs: [], skippedUpToDate, skippedUnavailable, unresolvableDeps };
    }

    if (state.page === 'plugins') renderMarketPage();
    const execResult = await executeMarketInstallSpecs(specs, {
      silentSummary: true,
      toleratePartialFailure: true,
    });
    if (market !== state.market) {
      return { started: false, specs, aborted: true };
    }

    const failedNames = [...new Set(
      (execResult?.failed || []).map((s) => s.name || s.namespace).filter(Boolean),
    )];
    const skipParts = [];
    if (skippedUpToDate.length) {
      skipParts.push(t('market_bundle_skip_up_to_date', {
        0: skippedUpToDate.length,
        1: skippedUpToDate.join(listSep),
      }));
    }
    if (skippedUnavailable.length) {
      skipParts.push(t('market_bundle_skip_unavailable', {
        0: skippedUnavailable.length,
        1: skippedUnavailable.join(listSep),
      }));
    }
    if (unresolvableDeps.length) {
      skipParts.push(t('market_bundle_skip_unresolvable_deps', {
        0: unresolvableDeps.length,
        1: unresolvableDeps.join(listSep),
      }));
    }
    if (failedNames.length) {
      skipParts.push(t('market_bundle_skip_failed', {
        0: failedNames.length,
        1: failedNames.join(listSep),
      }));
    }

    const hasWarning = Boolean(skippedUnavailable.length || unresolvableDeps.length || failedNames.length);
    const mode = execResult?.mode || currentMarketDownloadMode();
    if (!execResult || mode === 'backend') {
      const queuedList = execResult
        ? (Array.isArray(execResult.queued) ? execResult.queued : (execResult.failed?.length ? [] : (execResult.pending || [])))
        : toDownloadNames.map((name) => ({ name }));
      const queuedNames = [...new Set(queuedList.map((s) => s.name || s.namespace).filter(Boolean))];
      const existingNames = [...new Set(
        (execResult?.existing || []).map((item) => item.name || item.namespace).filter(Boolean),
      )];
      if (queuedNames.length) {
        const extraParts = [...skipParts];
        if (existingNames.length) {
          extraParts.unshift(t('market_bundle_already_staged_part', {
            0: existingNames.length,
            1: existingNames.join(listSep),
          }));
        }
        if (extraParts.length) {
          notify(t('market_bundle_download_queued_partial', {
            0: bundleLabel,
            1: queuedNames.join(listSep),
            2: extraParts.join(clauseSep),
          }), { kind: hasWarning ? 'warning' : 'success' });
        } else {
          notify(t('market_bundle_download_queued_summary', {
            0: bundleLabel,
            1: queuedNames.join(listSep),
          }), { kind: 'success' });
        }
      } else if (existingNames.length) {
        if (skipParts.length) {
          notify(t('market_bundle_already_staged_partial', {
            0: bundleLabel,
            1: existingNames.join(listSep),
            2: skipParts.join(clauseSep),
          }), { kind: hasWarning ? 'warning' : 'success' });
        } else {
          notify(t('market_bundle_already_staged_summary', {
            0: bundleLabel,
            1: existingNames.join(listSep),
          }), { kind: 'success' });
        }
      } else if (failedNames.length) {
        const failDetail = execResult?.error?.message
          ? formatMarketParenthetical(skipParts.join(clauseSep), execResult.error.message)
          : skipParts.join(clauseSep);
        notify(t('market_bundle_download_failed_summary', {
          0: bundleLabel,
          1: failDetail || t('operation_failed'),
        }), { kind: 'error' });
      } else {
        notify(t('market_bundle_already_downloading', { 0: bundleLabel }), { kind: 'info' });
      }
    } else {
      const downloadedList = Array.isArray(execResult.downloaded)
        ? execResult.downloaded
        : (execResult.results || []);
      const downloadedNames = [...new Set(
        downloadedList.map((item) => item.name || item.namespace).filter(Boolean),
      )];
      const existingNames = [...new Set(
        (execResult.existing || []).map((item) => item.name || item.namespace).filter(Boolean),
      )];
      if (downloadedNames.length) {
        const extraParts = [...skipParts];
        if (existingNames.length) {
          extraParts.unshift(t('market_bundle_already_staged_part', {
            0: existingNames.length,
            1: existingNames.join(listSep),
          }));
        }
        if (extraParts.length) {
          notify(t('market_bundle_download_partial_summary', {
            0: bundleLabel,
            1: downloadedNames.join(listSep),
            2: extraParts.join(clauseSep),
          }), { kind: hasWarning ? 'warning' : 'success' });
        } else {
          notify(t('market_bundle_download_done_summary', {
            0: bundleLabel,
            1: downloadedNames.join(listSep),
          }), { kind: 'success' });
        }
      } else if (existingNames.length) {
        if (skipParts.length) {
          notify(t('market_bundle_already_staged_partial', {
            0: bundleLabel,
            1: existingNames.join(listSep),
            2: skipParts.join(clauseSep),
          }), { kind: hasWarning ? 'warning' : 'success' });
        } else {
          notify(t('market_bundle_already_staged_summary', {
            0: bundleLabel,
            1: existingNames.join(listSep),
          }), { kind: 'success' });
        }
      } else if (!execResult.pending.length && !execResult.existing.length) {
        notify(t('market_bundle_already_downloading', { 0: bundleLabel }), { kind: 'info' });
      } else {
        notify(t('market_bundle_download_failed_summary', {
          0: bundleLabel,
          1: skipParts.join(clauseSep) || t('operation_failed'),
        }), { kind: 'error' });
      }
    }
    return { started: true, specs, skippedUpToDate, skippedUnavailable, unresolvableDeps, result: execResult };
  } finally {
    if (bundleId) market.downloadingBundles.delete(bundleId);
    if (market === state.market && state.page === 'plugins') renderMarketPage();
  }
}

async function checkMarketUpdates() {
  const ok = await loadMarketCatalog({ refresh: true });
  if (!ok) {
    if (state.market.error) notify(t('market_update_check_failed'), { kind: 'error' });
    return;
  }
  const plugins = (state.market.catalog?.plugins || []).map((p) => resolveMarketPluginVariant(p));
  const count = plugins
    .filter((p) => p.status !== 'blocked' && marketLocalPluginState(p).isUpdatable).length;
  if (count > 0) notify(t('market_update_check_found', { 0: count }), { kind: 'success' });
  else notify(t('market_update_check_none'), { kind: 'success' });
}

async function installAllUpdatableMarketPlugins() {
  const plugins = (state.market.catalog?.plugins || []).map((p) => resolveMarketPluginVariant(p));
  const updatable = plugins.filter((p) => p.status !== 'blocked' && marketLocalPluginState(p).isUpdatable);
  if (!updatable.length) return;
  await installMarketNamespaces(updatable.map((p) => p.namespace));
}

function uninstallMarketPlugin(plugin) {
  const localState = marketLocalPluginState(plugin);
  if (!localState.local || localState.isSource || !localState.local.opk_paths.length) return;
  const dependents = findReverseDependentsOfInstalled(plugin.namespace);
  if (dependents.length) {
    const confirmed = window.confirm(
      t('market_uninstall_reverse_dep_confirm', {
        0: plugin.name || plugin.namespace,
        1: dependents.join(', '),
      }),
    );
    if (!confirmed) return;
  }
  queueOpkDeletes(localState.local.opk_paths);
  openOpkBatch().catch(notifyError);
}

async function cancelMarketTask(taskId) {
  const task = state.market.tasks.get(taskId);
  if (!task || marketTaskFinished(task) || task.status === 'staging') return;
  if (task.mode === 'frontend') {
    const ctrl = state.market.frontendControllers.get(taskId);
    if (ctrl) ctrl.abort();
    task.status = 'cancelled';
    task.cancelled = true;
    task.error = t('market_download_cancelled');
    renderMarketTasksPanel();
    return;
  }
  const res = await api(`/api/plugins/market/tasks/${encodeURIComponent(taskId)}/cancel`, { method: 'POST' });
  if (res.task && mergeMarketTaskSnapshot(res.task, task)) await loadOpkFiles();
  renderMarketTasksPanel();
}

async function handleMarketTaskEvent(item) {
  if (state.market.clearedTaskIds.has(item.task_id)) return;
  const existing = state.market.tasks.get(item.task_id) || {
    task_id: item.task_id,
    mode: 'backend',
    source_id: item.source_id || '',
    namespace: item.namespace || '',
    name: item.namespace || '',
    tag: item.tag || '',
    attempts: [],
  };
  if (marketTaskFinished(existing)) return;
  if (item.type === 'market_task_progress') {
    state.market.tasks.set(item.task_id, {
      ...existing,
      status: 'downloading',
      downloaded: item.downloaded ?? existing.downloaded ?? 0,
      total: item.total ?? existing.total ?? 0,
      percent: item.percent ?? existing.percent ?? 0,
      speed_bps: item.speed_bps ?? 0,
      mirror_id: item.mirror_id || existing.mirror_id || '',
      resumed_from: item.resumed_from ?? existing.resumed_from ?? 0,
    });
    renderMarketTasksPanel();
    return;
  }
  if (item.type === 'market_task_done') {
    const summary = item.stage_summary;
    state.market.tasks.set(item.task_id, {
      ...existing,
      status: 'done',
      percent: 100,
      speed_bps: 0,
      upload_id: item.upload_id,
      stage_summary: summary,
    });
    // 历史事件中的摘要可能已过期、已提交或已被丢弃，以当前暂存清单为准。
    if (item.upload_id) await loadOpkFiles();
    renderMarketTasksPanel();
    const completedName = existing.name || item.name || item.namespace || existing.namespace || '';
    notify(t('market_download_complete_pending_review', { 0: completedName }), { kind: 'success' });
    if (state.page === 'plugins') renderMarketPage();
    return;
  }
  if (item.type === 'market_task_failed') {
    state.market.tasks.set(item.task_id, {
      ...existing,
      status: item.cancelled ? 'cancelled' : 'failed',
      cancelled: Boolean(item.cancelled),
      speed_bps: 0,
      error: item.error || t('operation_failed'),
      attempts: item.attempts || existing.attempts || [],
    });
    renderMarketTasksPanel();
    if (state.page === 'plugins') renderMarketPage();
  }
}

function setMarketView(view, { namespace = '', sourceId = '', bundleId = '' } = {}) {
  const m = state.market;
  const previousView = m.view;
  if (view === 'home' || view === 'browse') {
    m.lastListView = view;
    if (view === 'home') m.lastBundleListView = 'home';
    m.lastDetailOrigin = null;
  } else if (view === 'bundles') {
    m.lastBundleListView = 'bundles';
    m.lastDetailOrigin = null;
  } else if (view === 'bundle') {
    if (previousView === 'home' || previousView === 'bundles') m.lastBundleListView = previousView;
    m.lastDetailOrigin = null;
  } else if (view === 'detail') {
    if (previousView === 'bundle' && m.bundleId) {
      m.lastDetailOrigin = { view: 'bundle', bundleId: m.bundleId, sourceId: m.bundleSourceId };
    } else if (previousView !== 'detail') {
      m.lastDetailOrigin = null;
    }
  }
  m.view = view;
  if (view === 'detail' && namespace) {
    loadMarketDetail(namespace, sourceId).catch(notifyError);
  } else if (view === 'bundle' && bundleId) {
    loadMarketBundleDetail(bundleId, sourceId).catch(notifyError);
  }
  renderMarketPage();
  if (previousView !== view) {
    const target = $(`market-view-${view}`);
    if (target && !target.hidden) restartMotionClass(target, 'is-entering', 200);
  }
  if ($('page-scroll')) $('page-scroll').scrollTop = 0;
  updateBackToTop();
}

function buildMarketSearchText(plugin) {
  const cats = plugin.categories?.length ? plugin.categories : [plugin.category];
  return [
    plugin.name,
    plugin.namespace,
    plugin.author,
    plugin.summary,
    ...cats.flatMap((c) => [c, marketCategoryLabel(c)]),
    ...(plugin.tags || []).flatMap((tag) => [tag, marketTagLabel(tag)]),
  ].join(' ').toLowerCase();
}

function filterAndSortMarketPlugins(rawPlugins) {
  const m = state.market;
  const f = m.filters;
  const keyword = (f.q || '').trim().toLowerCase();
  const statuses = f.statuses.length ? f.statuses : ['active'];
  const plugins = rawPlugins.map((p) => resolveMarketPluginVariant(p, f.sourceId || ''));

  const filtered = plugins.filter((plugin) => {
    if (f.sourceId && !(plugin.available_sources || []).some((s) => s.source_id === f.sourceId)) return false;
    if (!statuses.includes(plugin.status)) return false;
    const cats = plugin.categories?.length ? plugin.categories : [plugin.category];
    if (f.categories.length && !cats.some((c) => f.categories.includes(c))) return false;
    if (f.tiers.length && !f.tiers.includes(plugin.trust_tier)) return false;
    if (f.tags.length && !f.tags.every((tag) => (plugin.tags || []).includes(tag))) return false;
    if (f.localStates.length) {
      const localState = marketLocalPluginState(plugin);
      const matchLocal = f.localStates.every((cond) => {
        if (cond === 'updatable') return localState.isUpdatable;
        if (cond === 'installed') return localState.isInstalled;
        if (cond === 'not_installed') return !localState.isInstalled;
        if (cond === 'compatible') return localState.compatible;
        return true;
      });
      if (!matchLocal) return false;
    }
    if (keyword && !buildMarketSearchText(plugin).includes(keyword)) return false;
    return true;
  });

  const sorted = [...filtered];
  if (f.sort === 'name') {
    sorted.sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), locale()));
  } else if (f.sort === 'namespace') {
    sorted.sort((a, b) => String(a.namespace || '').localeCompare(String(b.namespace || ''), locale()));
  } else if (f.sort === 'published_at') {
    sorted.sort((a, b) => String(b.latest?.published_at || '').localeCompare(String(a.latest?.published_at || '')));
  } else if (f.sort === 'trust') {
    sorted.sort((a, b) =>
      (MARKET_TRUST_RANK[a.trust_tier] ?? 9) - (MARKET_TRUST_RANK[b.trust_tier] ?? 9) ||
      String(a.name || '').localeCompare(String(b.name || ''), locale()),
    );
  }
  return sorted;
}

function paginateMarketItems(items, page) {
  const totalItems = items.length;
  const totalPages = Math.max(1, Math.ceil(totalItems / MARKET_PAGE_SIZE));
  const current = Math.min(Math.max(1, Math.floor(Number(page) || 1)), totalPages);
  const start = (current - 1) * MARKET_PAGE_SIZE;
  return {
    items: items.slice(start, start + MARKET_PAGE_SIZE),
    page: current,
    totalPages,
    totalItems,
  };
}

function collectMarketTagFacets(plugins, limit = 20) {
  const counts = new Map();
  for (const p of plugins) {
    for (const tag of p.tags || []) {
      if (isMarketCategoryTag(tag)) continue;
      counts.set(tag, (counts.get(tag) || 0) + 1);
    }
  }
  return [...counts.entries()]
    .map(([tag, count]) => ({ tag, count }))
    .sort((a, b) => b.count - a.count || a.tag.localeCompare(b.tag, locale()))
    .slice(0, limit);
}

function renderMarketTrustBadge(plugin, showSource = false) {
  const tier = plugin.trust_tier || 'community';
  const text = showSource && plugin.source_name
    ? `${plugin.source_name} · ${marketTrustLabel(tier)}`
    : marketTrustLabel(tier);
  return rawElement('span', text, {
    class: `market-badge market-trust-${tier}`,
    'data-trust': tier,
  });
}

function appendMarketSvnRequirement(row, latest, compatible) {
  const min = latest.min_olivos_svn;
  const max = latest.max_olivos_svn;
  if (!min && max == null) return;
  const current = state.market.runtime?.olivos_svn;
  if (!Number.isInteger(current) || compatible) return;
  const label = max == null ? t('market_requires_svn', { 0: min })
    : min ? t('market_requires_range_svn', { 0: min, 1: max }) : t('market_requires_max_svn', { 0: max });
  row.append(rawElement('span', label, {
    class: 'market-flag is-warning market-svn-warning',
  }));
}

function renderMarketPluginCard(plugin) {
  const latest = plugin.latest || {};
  const localState = marketLocalPluginState(plugin);
  const multiSource = (plugin.available_sources || []).length > 1 || plugin.source_id !== 'olivos-official';

  const card = element('article', null, {
    class: 'plugin-card market-plugin-card',
    role: 'listitem',
    'data-market-namespace': plugin.namespace,
  });

  const head = element('div', null, { class: 'plugin-card-head' });
  const titleGroup = element('div', null, { class: 'plugin-card-title-group' });
  const nameRow = element('div', null, { class: 'plugin-card-name-row' });
  const titleBtn = rawButton(
    plugin.name || plugin.namespace,
    () => setMarketView('detail', { namespace: plugin.namespace, sourceId: plugin.source_id }),
    'market-card-title-btn plugin-card-name',
  );
  const verText = `v${latest.version || '?'}(${latest.svn ?? '?'})`;
  nameRow.append(titleBtn, rawElement('span', verText, { class: 'plugin-version' }));
  const metaText = `${plugin.namespace} ${t('market_by_author', { 0: plugin.author || t('market_unknown_author') })}`;
  titleGroup.append(nameRow, rawElement('span', metaText, { class: 'plugin-card-namespace' }));
  head.append(titleGroup, renderMarketTrustBadge(plugin, multiSource));
  card.append(head);

  card.append(rawElement('p', plugin.summary || t('market_no_summary'), { class: 'plugin-desc market-card-summary' }));

  const tagsRow = element('div', null, { class: 'market-tags-row' });
  for (const cat of plugin.categories || [plugin.category]) {
    tagsRow.append(rawElement('span', marketCategoryLabel(cat), { class: 'market-tag' }));
  }
  for (const tag of (plugin.tags || []).filter((tg) => !isMarketCategoryTag(tg))) {
    tagsRow.append(rawElement('span', marketTagLabel(tag), { class: 'market-tag' }));
  }
  if (tagsRow.childElementCount) card.append(tagsRow);

  const flagsRow = element('div', null, { class: 'market-flags-row' });
  if (plugin.status !== 'active') {
    flagsRow.append(rawElement('span', marketStatusLabel(plugin.status), {
      class: `market-flag ${plugin.status === 'blocked' ? 'is-danger' : 'is-warning'}`,
    }));
  }
  if (localState.isSource) {
    flagsRow.append(element('span', 'market_source_occupied', { class: 'market-flag is-muted' }));
  } else if (localState.isUpdatable) {
    flagsRow.append(rawElement('span', t('market_installed_updatable_from', { 0: localState.local.version, 1: localState.local.svn }), {
      class: 'market-flag is-accent',
    }));
  } else if (localState.isInstalled) {
    flagsRow.append(element('span', 'market_already_installed', { class: 'market-flag is-success' }));
  }
  appendMarketSvnRequirement(flagsRow, latest, localState.compatible);
  if (latest.features?.has_webui) flagsRow.append(element('span', 'market_flag_has_webui', { class: 'market-flag' }));
  if (latest.features?.has_menu) flagsRow.append(element('span', 'market_flag_has_menu', { class: 'market-flag' }));
  if (latest.features?.has_schedule) flagsRow.append(element('span', 'market_flag_has_schedule', { class: 'market-flag' }));
  if (latest.audit?.has_binaries) {
    flagsRow.append(element('span', 'market_flag_has_binaries', { class: 'market-flag is-warning' }));
  }
  if ((plugin.available_sources || []).length > 1) {
    flagsRow.append(rawElement('span', t('market_multi_sources_count', { 0: plugin.available_sources.length }), {
      class: 'market-flag',
    }));
  }
  if (flagsRow.childElementCount) card.append(flagsRow);

  if (plugin.status !== 'active' && plugin.status_reason) {
    card.append(rawElement('p', plugin.status_reason, { class: 'hint market-status-reason' }));
  }

  const actions = element('div', null, { class: 'actions plugin-card-actions' });
  const activeTask = activeMarketTaskForPlugin(plugin.namespace);
  if (plugin.status === 'blocked') {
    const blockedBtn = button('market_status_blocked', () => {});
    blockedBtn.disabled = true;
    actions.append(blockedBtn);
  } else if (localState.isSource) {
    const srcBtn = button('market_source_occupied', () => {});
    srcBtn.disabled = true;
    actions.append(srcBtn);
  } else if (activeTask) {
    const downloadingBtn = button('market_downloading', () => {});
    downloadingBtn.disabled = true;
    actions.append(downloadingBtn);
  } else if (localState.stagedItem) {
    actions.append(button('market_in_draft_review', () => scrollToMarketPendingChanges(), 'primary'));
  } else if (localState.isUpdatable) {
    actions.append(button('market_action_update', () => installMarketPluginVersion(plugin), 'primary'));
  } else if (localState.isInstalled) {
    actions.append(button('market_action_reinstall', () => installMarketPluginVersion(plugin)));
    actions.append(button('market_action_uninstall', () => uninstallMarketPlugin(plugin)));
  } else {
    const { installable } = collectMarketDependencyChain(plugin, latest);
    const labelKey = installable.length ? 'market_action_install_with_deps' : 'market_action_install';
    actions.append(button(labelKey, () => installMarketPluginVersion(plugin), 'primary'));
  }

  actions.append(
    button('market_view_detail', () => setMarketView('detail', { namespace: plugin.namespace, sourceId: plugin.source_id })),
  );
  const repoUrl = safeMarketHttpsUrl(plugin.links?.repository);
  if (repoUrl) {
    actions.append(element('a', 'market_source_repo', {
      href: repoUrl,
      target: '_blank',
      rel: 'noopener noreferrer',
      class: 'button-link',
    }));
  }
  card.append(actions);
  return card;
}

function renderMarketTopbar() {
  if (!$('market-workbench')) return;
  const m = state.market;
  const bundleNavTab = m.lastBundleListView === 'home' ? 'home' : 'bundles';
  for (const btn of document.querySelectorAll('[data-market-view]')) {
    const active = btn.dataset.marketView === m.view
      || (m.view === 'bundle' && btn.dataset.marketView === bundleNavTab)
      || (m.view === 'detail' && btn.dataset.marketView === (m.lastDetailOrigin ? bundleNavTab : (m.lastListView || 'browse')));
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-selected', String(active));
  }

  const mode = currentMarketDownloadMode();
  const modeLocked = Boolean(m.overrides?.download_mode);
  for (const btn of document.querySelectorAll('[data-download-mode]')) {
    const active = btn.dataset.downloadMode === mode;
    btn.classList.toggle('active', active);
    btn.setAttribute('aria-pressed', String(active));
    btn.disabled = modeLocked;
  }
  syncSegmentedIndicator($('market-view-switch'));
  syncSegmentedIndicator($('market-download-mode'));

  const probeBtn = $('market-probe-btn');
  if (probeBtn) {
    probeBtn.disabled = m.probing || m.loading;
    const strategy = m.config?.mirror?.strategy || 'auto';
    if (m.probing) {
      probeBtn.textContent = t('market_probing');
    } else if (strategy === 'direct') {
      probeBtn.textContent = t('market_mirror_direct_short');
    } else {
      const probes = Object.values(currentMarketProbes(mode)).filter((p) => p && p.ok && typeof p.rtt_ms === 'number');
      probes.sort((a, b) => a.rtt_ms - b.rtt_ms);
      probeBtn.textContent = probes.length
        ? `${probes[0].name || probes[0].id} · ${Math.round(probes[0].rtt_ms)}ms`
        : t('market_probe_mirrors');
    }
  }

  if ($('market-refresh-btn')) {
    $('market-refresh-btn').disabled = m.loading;
  }
  if ($('market-check-update-btn')) {
    $('market-check-update-btn').disabled = m.loading;
  }
  if ($('market-review-draft')) {
    $('market-review-draft').textContent = t('review_pending_changes', {
      0: state.opk.uploads.size + state.opk.deletes.size,
    });
  }

  const meta = $('market-sync-meta');
  if (!meta) return;
  meta.replaceChildren();
  const cat = m.catalog;
  if (!cat) {
    if (m.loading) meta.append(element('span', 'market_loading_catalog', { class: 'hint' }));
    return;
  }
  const sourceLabel = cat.sources?.length > 1
    ? t('market_sources_active_count', { 0: cat.sources.filter((s) => s.plugin_count > 0 || s.ok).length })
    : (cat.name || cat.source_id || 'olivos-official');
  meta.append(
    rawElement('span', `${t('market_current_source')}: ${sourceLabel}`, { class: 'market-meta-item' }),
    rawElement('span', `${t('market_index_generated_at')}: ${formatMarketDateTime(cat.generated_at)}`, {
      class: 'market-meta-item mono',
    }),
    rawElement('span', `${t('market_local_fetched_at')}: ${formatMarketDateTime(cat.fetched_at)}`, {
      class: 'market-meta-item mono',
    }),
  );
  if (cat.stale) {
    meta.append(element('span', 'market_showing_cached_data', { class: 'market-flag is-warning' }));
  }
}

function renderMarketAlertBanner() {
  const banner = $('market-alert-banner');
  if (!banner) return;
  banner.replaceChildren();
  const messages = [];
  const reloadRequired = Boolean(state.opk.inventory?.reload_required ?? state.market.runtime?.reload_required);
  banner.classList.toggle('market-reload-callout', reloadRequired);
  if (reloadRequired) {
    const row = element('div', null, { class: 'market-alert-row' });
    row.append(
      element('strong', 'plugin_files_changed_reload_plugins_to_apply'),
      (() => {
        const reloadButton = button('reload_plugins_now', () => runAction('reload', '/api/plugins/reload', t('reloading_plugins')), 'primary');
        reloadButton.id = 'market-reload-plugins';
        reloadButton.dataset.reloadButton = '';
        reloadButton.dataset.reloadLabel = 'reload_plugins_now';
        return reloadButton;
      })(),
    );
    banner.append(row);
  }
  const pushMessage = (text) => {
    if (text && !messages.includes(text)) messages.push(text);
  };
  if (state.market.configError) pushMessage(state.market.configError);
  if (state.market.catalog && state.market.error) {
    pushMessage(state.market.error);
    for (const detail of state.market.errorDetails || []) pushMessage(detail);
  }
  if (state.market.catalog?.stale) pushMessage(t('market_stale_fallback_notice'));
  for (const err of state.market.catalog?.errors || []) {
    pushMessage(formatMarketSourceError(err));
  }
  if (messages.length) banner.append(opkMessages(messages));
  banner.hidden = !banner.childElementCount;
  syncReloadButtons();
}

function renderMarketTasksPanel() {
  const panel = $('market-tasks-panel');
  const list = $('market-tasks-list');
  if (!panel || !list) return;
  const tasks = [...state.market.tasks.values()]
    .filter((task) => task.status !== 'done' || state.opk.uploads.has(task.upload_id)).reverse();
  if (tasks.length) {
    showWithMotion(panel, { durationMs: 200 });
    list.replaceChildren();
  } else {
    hideWithMotion(panel, {
      durationMs: 140,
      onHidden: () => {
        if (panel.hidden) list.replaceChildren();
      },
    });
    return;
  }
  if ($('market-tasks-review')) {
    const pendingCount = state.opk.uploads.size + state.opk.deletes.size;
    $('market-tasks-review').hidden = pendingCount === 0;
    $('market-tasks-review').textContent = t('review_pending_changes', { 0: pendingCount });
  }

  const hasFinished = tasks.some(marketTaskFinished);
  if ($('market-tasks-clear')) $('market-tasks-clear').disabled = !hasFinished;

  for (const task of tasks) {
    const row = element('div', null, {
      class: `market-task-card is-${task.status}`,
      role: 'listitem',
      'data-task-id': task.task_id,
    });
    const head = element('div', null, { class: 'market-task-head' });
    const titleText = `${task.name || task.namespace} (${task.tag || task.version || ''})`;
    head.append(rawElement('strong', titleText));
    const badges = element('div', null, { class: 'market-flags-row' });
    badges.append(element('span', task.mode === 'backend' ? 'market_backend_download' : 'market_frontend_download', {
      class: 'market-flag',
    }));
    if (task.mirror_id) badges.append(rawElement('span', task.mirror_id, { class: 'market-flag mono' }));
    if (task.resumed_from > 0) {
      badges.append(rawElement('span', t('market_resumed_from_offset', { 0: formatBytes(task.resumed_from) }), {
        class: 'market-flag is-accent',
      }));
    }
    head.append(badges);
    row.append(head);

    if (task.status === 'queued' || task.status === 'downloading' || task.status === 'staging') {
      const progWrap = element('div', null, { class: 'market-task-progress-row' });
      const prog = element('progress', null, { max: '100', value: String(task.percent || 0) });
      const speedText = task.speed_bps > 0 ? ` · ${formatBytes(task.speed_bps)}/s` : '';
      const countText = `${formatBytes(task.downloaded || 0)} / ${formatBytes(task.total || 0)} (${task.percent || 0}%)${speedText}`;
      const cancelBtn = button('cancel', () => cancelMarketTask(task.task_id));
      cancelBtn.disabled = task.status === 'staging';
      progWrap.append(prog, rawElement('span', countText, { class: 'mono hint' }), cancelBtn);
      row.append(progWrap);
    } else if (task.status === 'done') {
      const doneRow = element('div', null, { class: 'market-task-actions' });
      doneRow.append(element('span', 'market_task_staged_ready', { class: 'hint' }));
      row.append(doneRow);
    } else {
      row.append(rawElement('p', task.error || t('operation_failed'), { class: 'opk-errors' }));
      if (task.attempts?.length) {
        row.append(opkMessages(task.attempts.map((a) => `${a.host} (${a.mirror_id}): ${a.error}`), 'opk-errors'));
      }
      if (!task.cancelled && task.retry_spec) {
        const retryActions = element('div', null, { class: 'market-task-actions' });
        retryActions.append(button('retry', () => executeMarketInstallSpecs([task.retry_spec], { forceMode: task.mode })));
        if ((state.market.config?.mirror?.strategy || 'auto') === 'direct') {
          retryActions.append(button(
            'market_switch_to_auto_mirror_retry',
            () => switchMirrorStrategyAndRetry('auto', [task.retry_spec], task.mode),
            'primary',
          ));
        }
        if (state.market.config?.auto_suggest_fallback !== false) {
          const altMode = task.mode === 'frontend' ? 'backend' : 'frontend';
          const altKey = altMode === 'backend' ? 'market_switch_to_backend_retry' : 'market_switch_to_frontend_retry';
          retryActions.append(button(altKey, () => executeMarketInstallSpecs([task.retry_spec], { forceMode: altMode }), 'primary'));
        }
        const manualUrl = safeMarketHttpsUrl(task.retry_spec.asset?.origin_url);
        if (manualUrl) {
          retryActions.append(element('a', 'market_manual_download_opk', {
            href: manualUrl,
            target: '_blank',
            rel: 'noopener noreferrer',
            class: 'button-link',
          }));
        }
        retryActions.append(button('upload_local_opk_to_install', () => openOpkBatch()));
        row.append(retryActions);
      }
    }
    list.append(row);
  }
}

function renderMarketHomeView() {
  const cat = state.market.catalog;
  if (!cat || !$('market-view-home')) return;
  const plugins = (cat.plugins || []).map((p) => resolveMarketPluginVariant(p));
  const officialCount = plugins.filter((p) => p.trust_tier === 'official').length;
  const verifiedCount = plugins.filter((p) => p.trust_tier === 'verified').length;
  const communityCount = Math.max(0, plugins.length - officialCount - verifiedCount);
  let updatableCount = 0;
  let installedCount = 0;
  const categoryCounts = new Map();
  for (const p of plugins) {
    const ls = marketLocalPluginState(p);
    if (ls.isInstalled) installedCount += 1;
    if (ls.isUpdatable) updatableCount += 1;
    for (const c of p.categories || [p.category]) {
      categoryCounts.set(c, (categoryCounts.get(c) || 0) + 1);
    }
  }

  const statsGrid = $('market-stats-grid');
  statsGrid.replaceChildren();
  const bundles = cat.bundles || [];
  const statItems = [
    [`${plugins.length} / ${bundles.length}`, t('market_stat_plugins_bundles')],
    [`${officialCount} / ${verifiedCount} / ${communityCount}`, t('market_stat_official_verified')],
    [`${installedCount} / ${updatableCount}`, t('market_stat_installed_updatable')],
    [formatMarketDate(cat.generated_at), t('market_index_generated_at')],
  ];
  for (const [val, label] of statItems) {
    const card = element('div', null, { class: 'panel market-stat-card' });
    card.append(
      rawElement('strong', val, { class: 'market-stat-value mono' }),
      rawElement('span', label, { class: 'market-stat-label hint' }),
    );
    statsGrid.append(card);
  }

  const catGrid = $('market-home-categories');
  catGrid.replaceChildren();
  for (const category of MARKET_CATEGORIES) {
    const count = categoryCounts.get(category.id) || 0;
    const chip = element('button', null, {
      type: 'button',
      class: `market-category-chip${count === 0 ? ' is-empty' : ''}`,
    });
    chip.append(
      rawElement('span', marketCategoryLabel(category.id)),
      rawElement('span', String(count), { class: 'market-chip-count mono' }),
    );
    chip.addEventListener('click', () => {
      state.market.filters = { ...defaultMarketFilters(), categories: [category.id] };
      setMarketView('browse');
    });
    catGrid.append(chip);
  }

  const featuredGrid = $('market-featured-grid');
  featuredGrid.replaceChildren();
  const activePool = plugins.filter((p) => p.status === 'active');
  let featuredPlugin = activePool.find((p) => p.namespace === state.market.featuredNamespace) || null;
  if (!featuredPlugin) {
    featuredPlugin = pickMarketRandomItem(activePool, (p) => p.namespace);
    state.market.featuredNamespace = featuredPlugin?.namespace || '';
  }
  $('market-featured-refresh').disabled = activePool.length <= 1;
  if (featuredPlugin) featuredGrid.append(renderMarketPluginCard(featuredPlugin));

  const bundlesSection = $('market-home-bundles-section');
  const bundlesGrid = $('market-home-bundles-grid');
  if (bundlesSection && bundlesGrid) {
    const bundles = cat.bundles || [];
    let featuredBundle = bundles.find((bundle) => marketBundleShowcaseKey(bundle) === state.market.featuredBundleKey)
      || null;
    if (!featuredBundle) {
      featuredBundle = pickMarketRandomItem(bundles, marketBundleShowcaseKey);
      state.market.featuredBundleKey = featuredBundle ? marketBundleShowcaseKey(featuredBundle) : '';
    }
    bundlesGrid.replaceChildren();
    bundlesSection.hidden = bundles.length === 0;
    const showcase = $('market-home-showcase');
    if (showcase) showcase.classList.toggle('is-single', bundles.length === 0);
    const bundlesRefresh = $('market-home-bundles-refresh');
    if (bundlesRefresh) bundlesRefresh.disabled = bundles.length <= 1;
    if (featuredBundle) bundlesGrid.append(renderMarketBundleCard(featuredBundle));
  }
}

function marketBundleShowcaseKey(bundle) {
  return `${bundle?.source_id || ''}:${bundle?.bundle_id || ''}`;
}

function pickMarketRandomItem(items, getKey, currentKey = '') {
  if (!items.length) return null;
  if (items.length === 1) return items[0];
  const candidates = currentKey ? items.filter((item) => getKey(item) !== currentKey) : items;
  const pool = candidates.length ? candidates : items;
  return pool[Math.floor(Math.random() * pool.length)];
}

function refreshMarketShowcase(target) {
  const cat = state.market.catalog;
  if (!cat) return;
  if (target === 'bundles') {
    const bundles = cat.bundles || [];
    const next = pickMarketRandomItem(bundles, marketBundleShowcaseKey, state.market.featuredBundleKey);
    state.market.featuredBundleKey = next ? marketBundleShowcaseKey(next) : '';
  } else {
    const activePool = (cat.plugins || []).filter((plugin) => plugin.status === 'active');
    const next = pickMarketRandomItem(activePool, (plugin) => plugin.namespace, state.market.featuredNamespace);
    state.market.featuredNamespace = next?.namespace || '';
  }
  state.market.featuredSeed += 1;
  renderMarketHomeView();
  const grid = $(target === 'bundles' ? 'market-home-bundles-grid' : 'market-featured-grid');
  const card = grid?.firstElementChild;
  if (card) restartMotionClass(card, 'is-card-swapped', 200);
}

function appendMarketBundleStatusBadges(container, counts) {
  if (!counts.total) {
    container.append(element('span', 'market_bundle_no_members', { class: 'market-flag is-muted' }));
    return;
  }
  if (counts.upToDate === counts.total) {
    container.append(element('span', 'market_bundle_all_latest_badge', { class: 'market-flag is-success' }));
    return;
  }
  if (counts.missing > 0) {
    container.append(rawElement('span', t('market_bundle_status_missing', { 0: counts.missing }), {
      class: 'market-flag is-accent',
    }));
  }
  if (counts.updatable > 0) {
    container.append(rawElement('span', t('market_bundle_status_updatable', { 0: counts.updatable }), {
      class: 'market-flag is-accent',
    }));
  }
  if (counts.staged > 0) {
    container.append(rawElement('span', t('market_bundle_status_staged', { 0: counts.staged }), {
      class: 'market-flag is-accent',
    }));
  }
  if (counts.upToDate > 0) {
    container.append(rawElement('span', t('market_bundle_status_up_to_date', { 0: counts.upToDate }), {
      class: 'market-flag is-success',
    }));
  }
  if (counts.unavailable > 0) {
    container.append(rawElement('span', t('market_bundle_status_unavailable', { 0: counts.unavailable }), {
      class: 'market-flag is-warning',
    }));
  }
}

function renderMarketBundleCard(rawBundle) {
  const bundle = resolveMarketBundleVariant(rawBundle);
  const { members, counts, downloading } = evaluateMarketBundle(bundle);
  const variants = rawBundle.available_sources || [];

  const card = element('article', null, {
    class: 'plugin-card market-plugin-card market-bundle-card',
    role: 'listitem',
    'data-market-bundle': bundle.bundle_id,
  });

  const head = element('div', null, { class: 'plugin-card-head' });
  const titleGroup = element('div', null, { class: 'plugin-card-title-group' });
  const nameRow = element('div', null, { class: 'plugin-card-name-row' });
  const titleBtn = rawButton(
    bundle.name || bundle.bundle_id,
    () => setMarketView('bundle', { bundleId: bundle.bundle_id, sourceId: bundle.source_id }),
    'market-card-title-btn plugin-card-name',
  );
  nameRow.append(
    titleBtn,
    rawElement('span', t('market_bundle_plugin_count', { 0: counts.total }), { class: 'plugin-version' }),
  );
  titleGroup.append(nameRow, rawElement('span', bundle.bundle_id, { class: 'plugin-card-namespace' }));
  head.append(titleGroup);
  if (variants.length > 1 || (bundle.source_id && bundle.source_id !== 'olivos-official')) {
    head.append(rawElement('span', bundle.source_name || bundle.source_id, { class: 'market-badge' }));
  }
  card.append(head);

  card.append(rawElement('p', bundle.summary || t('market_no_summary'), { class: 'plugin-desc market-card-summary' }));

  if ((bundle.tags || []).length) {
    const tagsRow = element('div', null, { class: 'market-tags-row' });
    for (const tag of bundle.tags) {
      tagsRow.append(rawElement('span', marketTagLabel(tag), { class: 'market-tag' }));
    }
    card.append(tagsRow);
  }

  if (members.length) {
    const preview = element('div', null, { class: 'market-bundle-preview' });
    for (const member of members.slice(0, 4)) {
      preview.append(rawElement('span', member.displayName, { class: 'market-bundle-preview-chip' }));
    }
    if (members.length > 4) {
      preview.append(rawElement('span', t('market_bundle_member_more', { 0: members.length - 4 }), {
        class: 'market-bundle-preview-more mono',
      }));
    }
    card.append(preview);
  }

  const statusRow = element('div', null, { class: 'market-flags-row' });
  appendMarketBundleStatusBadges(statusRow, counts);
  if (variants.length > 1) {
    statusRow.append(rawElement('span', t('market_multi_sources_count', { 0: variants.length }), {
      class: 'market-flag',
    }));
  }
  card.append(statusRow);

  if (variants.length > 1) {
    const sourceRow = element('div', null, { class: 'market-bundle-card-source' });
    const srcSelect = rawElement('select', null, {
      'aria-label': t('market_bundle_source_select'),
      class: 'market-bundle-source-select',
    });
    for (const v of variants) {
      srcSelect.append(rawElement('option', v.source_name || v.source_id, { value: v.source_id }));
    }
    srcSelect.value = bundle.source_id;
    srcSelect.addEventListener('change', () => {
      state.market.selectedSourceByBundle.set(bundle.bundle_id, srcSelect.value);
      renderMarketPage();
    });
    sourceRow.append(element('span', 'market_switch_source_label', { class: 'hint' }), srcSelect);
    enhanceSelect(srcSelect);
    card.append(sourceRow);
  }

  const actions = element('div', null, { class: 'actions plugin-card-actions' });
  if (downloading) {
    const dlBtn = button('market_downloading', () => {});
    dlBtn.disabled = true;
    actions.append(dlBtn);
  } else if (counts.actionable === 0 && counts.staged > 0) {
    actions.append(button('market_in_draft_review', () => scrollToMarketPendingChanges(), 'primary'));
  } else {
    const dlText = counts.actionable > 0
      ? t('market_bundle_download_action_count', { 0: counts.actionable })
      : t('market_bundle_download_one_click');
    const dlBtn = rawButton(dlText, () => installMarketBundle(bundle), counts.actionable > 0 ? 'primary' : '');
    actions.append(dlBtn);
  }
  actions.append(
    button('market_view_detail', () => setMarketView('bundle', { bundleId: bundle.bundle_id, sourceId: bundle.source_id })),
  );
  card.append(actions);
  return card;
}

function renderMarketBundlesView() {
  const cat = state.market.catalog;
  if (!cat || !$('market-view-bundles')) return;
  const bundles = cat.bundles || [];
  const grid = $('market-bundles-grid');
  const empty = $('market-bundles-empty');
  const countEl = $('market-bundles-count');
  if (countEl) {
    countEl.textContent = t('market_bundles_count_summary', { 0: bundles.length });
  }
  grid.replaceChildren();
  empty.replaceChildren();
  if (!bundles.length) {
    grid.hidden = true;
    empty.hidden = false;
    empty.append(
      element('h3', 'market_bundles_empty'),
      element('p', 'market_bundles_empty_hint', { class: 'hint' }),
      button('market_all_plugins', () => setMarketView('browse')),
    );
    return;
  }
  grid.hidden = false;
  empty.hidden = true;
  for (const rawBundle of bundles) {
    grid.append(renderMarketBundleCard(rawBundle));
  }
}

function renderMarketBundleDetailView() {
  const container = $('market-bundle-content');
  const sourcesBar = $('market-bundle-sources');
  if (!container || !sourcesBar) return;
  container.replaceChildren();
  sourcesBar.replaceChildren();

  const m = state.market;
  const backBtn = $('market-bundle-back');
  if (backBtn) {
    backBtn.textContent = m.lastBundleListView === 'home'
      ? t('market_bundle_back_home')
      : t('market_bundle_back');
  }
  const rawBundle = (m.catalog?.bundles || []).find((b) => b.bundle_id === m.bundleId);
  if (!rawBundle) {
    sourcesBar.hidden = true;
    const box = element('div', null, { class: 'panel market-state-box' });
    box.append(
      element('h3', 'market_bundle_not_found'),
      button('market_bundle_back', () => setMarketView('bundles')),
    );
    container.append(box);
    return;
  }

  const bundle = resolveMarketBundleVariant(rawBundle, m.bundleSourceId);
  const variants = rawBundle.available_sources || [];
  if (variants.length > 1) {
    sourcesBar.hidden = false;
    sourcesBar.append(element('span', 'market_switch_source_label', { class: 'hint' }));
    const sw = element('div', null, { class: 'segmented-switch' });
    for (const v of variants) {
      const active = v.source_id === bundle.source_id;
      const btn = rawButton(v.source_name || v.source_id, () => {
        m.selectedSourceByBundle.set(bundle.bundle_id, v.source_id);
        loadMarketBundleDetail(bundle.bundle_id, v.source_id).catch(notifyError);
      }, active ? 'active' : '');
      btn.setAttribute('aria-pressed', String(active));
      sw.append(btn);
    }
    sourcesBar.append(sw);
    syncSegmentedIndicator(sw, { immediate: true });
  } else {
    sourcesBar.hidden = true;
  }

  const cacheKey = `${bundle.source_id}:${bundle.bundle_id}`;
  const detail = m.bundleDetailCache.get(cacheKey) || null;
  const { members, counts, downloading } = evaluateMarketBundle(bundle, detail);

  const headerCard = element('section', null, { class: 'panel market-detail-header-card' });
  const headRow = element('div', null, { class: 'market-detail-head' });
  const headCopy = element('div', null, { class: 'market-detail-title-wrap' });
  const metaParts = [bundle.bundle_id, t('market_bundle_plugin_count', { 0: counts.total })];
  if (detail?.generated_at) metaParts.push(formatMarketDate(detail.generated_at));
  headCopy.append(
    rawElement('h2', detail?.name || bundle.name || bundle.bundle_id),
    rawElement('p', metaParts.join(' · '), { class: 'mono hint' }),
  );
  headRow.append(headCopy, rawElement('span', bundle.source_name || bundle.source_id || 'olivos-official', {
    class: 'market-badge',
  }));
  headerCard.append(headRow);

  const summaryText = (detail?.summary && detail.summary.trim()) || bundle.summary || t('market_no_summary');
  headerCard.append(rawElement('p', summaryText, { class: 'market-detail-summary' }));

  const flagsRow = element('div', null, { class: 'market-flags-row' });
  const detailTags = Array.isArray(detail?.tags) ? detail.tags : (bundle.tags || []);
  for (const tag of detailTags) {
    flagsRow.append(rawElement('span', marketTagLabel(tag), { class: 'market-tag' }));
  }
  appendMarketBundleStatusBadges(flagsRow, counts);
  headerCard.append(flagsRow);

  const actionBar = element('div', null, { class: 'market-detail-actions' });
  if (downloading) {
    const dlBtn = button('market_downloading', () => {});
    dlBtn.disabled = true;
    actionBar.append(dlBtn);
  } else if (counts.actionable === 0 && counts.staged > 0) {
    actionBar.append(button('market_in_draft_review', () => scrollToMarketPendingChanges(), 'primary'));
  } else {
    actionBar.append(
      button('market_bundle_download_full', () => installMarketBundle(bundle, detail), counts.actionable > 0 ? 'primary' : ''),
    );
  }

  const linksObj = detail?.links || {};
  const linkDefs = [
    ['homepage', 'market_link_homepage'],
    ['repository', 'market_source_repo'],
    ['docs', 'market_link_docs'],
    ['issues', 'market_link_issues'],
    ['forum', 'market_link_forum'],
  ];
  const renderedLinkKeys = new Set();
  for (const [field, key] of linkDefs) {
    const url = safeMarketHttpsUrl(linksObj[field]);
    if (url) {
      renderedLinkKeys.add(field);
      actionBar.append(element('a', key, {
        href: url,
        target: '_blank',
        rel: 'noopener noreferrer',
        class: 'button-link',
      }));
    }
  }
  for (const [field, rawUrl] of Object.entries(linksObj)) {
    if (renderedLinkKeys.has(field)) continue;
    const url = safeMarketHttpsUrl(rawUrl);
    if (url) {
      actionBar.append(rawElement('a', field, {
        href: url,
        target: '_blank',
        rel: 'noopener noreferrer',
        class: 'button-link',
      }));
    }
  }
  headerCard.append(actionBar);
  container.append(headerCard);

  if (m.bundleLoading) {
    container.append(element('div', 'market_loading_bundle', { class: 'panel market-detail-section hint' }));
  } else if (m.bundleError) {
    const errWrap = element('div', null);
    errWrap.append(
      rawElement('p', m.bundleError, { class: 'opk-errors' }),
      button('retry', () => loadMarketBundleDetail(bundle.bundle_id, bundle.source_id, { force: true })),
    );
    container.append(renderMarketDetailSection('market_bundle_load_failed', errWrap));
  }

  const descText = (detail?.description && detail.description.trim()) || summaryText;
  if (descText) {
    container.append(renderMarketDetailSection('description', rawElement('p', descText, {
      class: 'market-detail-description',
    })));
  }

  const membersBox = element('div', null, { class: 'market-bundle-members-wrap' });
  if (!members.length) {
    membersBox.append(element('p', 'market_bundle_no_members', { class: 'hint' }));
  } else {
    const list = element('ul', null, { class: 'market-bundle-member-list' });
    for (const member of members) {
      const li = element('li', null, {
        class: `market-bundle-member-row is-${member.status}`,
        'data-bundle-member': member.namespace,
      });
      const mainCol = element('div', null, { class: 'market-bundle-member-main' });
      const titleLine = element('div', null, { class: 'market-bundle-member-title' });
      if (member.plugin) {
        titleLine.append(rawButton(member.displayName, () => {
          setMarketView('detail', { namespace: member.plugin.namespace, sourceId: member.plugin.source_id });
        }, 'market-dep-link market-bundle-member-link'));
      } else {
        titleLine.append(rawElement('strong', member.displayName));
      }
      titleLine.append(rawElement('span', member.namespace, { class: 'mono hint market-bundle-member-ns' }));
      if (
        member.plugin
        && bundle.source_id
        && member.plugin.source_id
        && member.plugin.source_id !== bundle.source_id
      ) {
        titleLine.append(rawElement('span', member.plugin.source_name || member.plugin.source_id, {
          class: 'market-flag market-bundle-member-source',
        }));
      }
      if (member.optional) {
        titleLine.append(element('span', 'market_optional_tag', { class: 'market-flag' }));
      }
      mainCol.append(titleLine);
      if (member.note) {
        mainCol.append(rawElement('p', member.note, { class: 'hint market-bundle-member-note' }));
      }

      const metaCol = element('div', null, { class: 'market-bundle-member-meta' });
      if (member.plugin?.latest) {
        const latest = member.plugin.latest;
        metaCol.append(rawElement('span', `v${latest.version || '?'}(${latest.svn ?? '?'})`, {
          class: 'mono hint market-bundle-member-ver',
        }));
      }
      if (member.activeTask) {
        metaCol.append(element('span', 'market_downloading', { class: 'market-flag is-accent' }));
      } else if (member.stagedItem) {
        metaCol.append(element('span', 'market_in_draft_review', { class: 'market-flag is-accent' }));
      }
      let statusTone = 'is-muted';
      if (member.status === 'up_to_date') statusTone = 'is-success';
      else if (member.status === 'updatable' || member.status === 'missing') statusTone = 'is-accent';
      else if (member.status === 'blocked') statusTone = 'is-danger';
      else if (member.status === 'unavailable' || member.status === 'source_occupied') statusTone = 'is-warning';
      metaCol.append(rawElement('span', member.reason, { class: `market-flag ${statusTone}` }));

      li.append(mainCol, metaCol);
      list.append(li);
    }
    membersBox.append(list);
  }
  container.append(renderMarketDetailSection('market_bundle_members_title', membersBox));

  if (detail?.maintainers?.length) {
    const ul = element('ul', null, { class: 'market-info-list' });
    for (const maint of detail.maintainers) {
      const li = element('li');
      li.append(rawElement('strong', maint.name || t('market_unknown_author')));
      if (maint.github) {
        li.append(' · ', rawElement('a', `@${maint.github}`, {
          href: `https://github.com/${encodeURIComponent(maint.github)}`,
          target: '_blank',
          rel: 'noopener noreferrer',
        }));
      } else if (safeMarketHttpsUrl(maint.url)) {
        li.append(' · ', rawElement('a', maint.url, {
          href: maint.url,
          target: '_blank',
          rel: 'noopener noreferrer',
        }));
      }
      ul.append(li);
    }
    container.append(renderMarketDetailSection('market_maintainers', ul));
  }
}

function renderMarketFilterGroup(container, groupId, titleKey, options, selected, onToggle, { lockLast = false } = {}) {
  const query = state.market.filterQuery.trim().toLowerCase();
  const titleText = t(titleKey);
  const titleMatches = query && titleText.toLowerCase().includes(query);
  const visible = query && !titleMatches
    ? options.filter((o) => String(o.label).toLowerCase().includes(query))
    : options;
  if (!visible.length) return;

  const collapsed = state.market.collapsedFilterGroups.has(groupId) && !query;
  const group = element('div', null, { class: 'market-filter-group' });
  const toggle = rawButton(null, () => {
    if (state.market.collapsedFilterGroups.has(groupId)) {
      state.market.collapsedFilterGroups.delete(groupId);
      expandingMarketFilterGroupId = groupId;
    } else {
      state.market.collapsedFilterGroups.add(groupId);
      expandingMarketFilterGroupId = '';
    }
    renderMarketBrowseView();
  }, 'market-filter-group-toggle');
  toggle.setAttribute('aria-expanded', String(!collapsed));
  toggle.append(rawElement('span', titleText), rawElement('span', collapsed ? '+' : '−', { class: 'mono' }));
  group.append(toggle);

  if (!collapsed) {
    const justExpanded = expandingMarketFilterGroupId === groupId;
    if (justExpanded) expandingMarketFilterGroupId = '';
    const list = element('div', null, {
      class: `market-filter-list${visible.length > 10 ? ' is-scrollable' : ''}${justExpanded ? ' is-entering' : ''}`,
    });
    for (const opt of visible) {
      const active = selected.includes(opt.id);
      const locked = Boolean(lockLast && active && selected.length === 1);
      const row = rawButton(null, () => {
        if (locked) return;
        onToggle(opt.id, !active);
      }, `market-filter-row${active ? ' is-active' : ''}`);
      row.setAttribute('aria-pressed', String(active));
      if (locked) row.disabled = true;
      row.append(rawElement('span', opt.label, { class: 'market-filter-row-label' }));
      if (opt.count !== undefined) {
        row.append(rawElement('span', String(opt.count), { class: 'market-chip-count mono' }));
      }
      list.append(row);
    }
    group.append(list);
  }
  container.append(group);
}

function renderMarketBrowseView() {
  const cat = state.market.catalog;
  if (!cat || !$('market-view-browse')) return;
  const m = state.market;
  const f = m.filters;
  const plugins = cat.plugins || [];

  const filterDialog = $('market-filters-dialog');
  if (filterDialog) {
    const mobileFilters = (typeof window !== 'undefined' && window.matchMedia)
      ? window.matchMedia('(max-width: 900px)').matches
      : true;
    if (mobileFilters && m.mobileFiltersOpen) {
      openDialogSmooth(filterDialog);
    } else if (filterDialog.open) {
      closeDialogSmooth(filterDialog, { immediate: true });
    }
  }
  $('market-mobile-filter-btn')?.setAttribute('aria-expanded', String(m.mobileFiltersOpen));
  if ($('market-browse-search') && document.activeElement !== $('market-browse-search')) {
    $('market-browse-search').value = f.q;
  }
  if ($('market-filter-query') && document.activeElement !== $('market-filter-query')) {
    $('market-filter-query').value = m.filterQuery;
  }

  const sortSelect = $('market-sort-select');
  if (sortSelect) {
    sortSelect.replaceChildren();
    for (const opt of MARKET_SORT_OPTIONS) {
      sortSelect.append(rawElement('option', t(opt.key), { value: opt.id }));
    }
    sortSelect.value = f.sort;
  }

  const updatablePlugins = plugins
    .map((p) => resolveMarketPluginVariant(p))
    .filter((p) => p.status !== 'blocked' && marketLocalPluginState(p).isUpdatable);
  const updateAllBtn = $('market-update-all-btn');
  if (updateAllBtn) {
    updateAllBtn.hidden = updatablePlugins.length === 0;
    updateAllBtn.textContent = t('market_update_all_count', { 0: updatablePlugins.length });
  }

  const catCounts = new Map();
  const tierCounts = new Map();
  const statusCounts = new Map();
  const localCounts = { updatable: 0, installed: 0, not_installed: 0, compatible: 0 };
  for (const p of plugins) {
    for (const c of p.categories || [p.category]) catCounts.set(c, (catCounts.get(c) || 0) + 1);
    tierCounts.set(p.trust_tier, (tierCounts.get(p.trust_tier) || 0) + 1);
    statusCounts.set(p.status, (statusCounts.get(p.status) || 0) + 1);
    const ls = marketLocalPluginState(p);
    if (ls.isUpdatable) localCounts.updatable += 1;
    if (ls.isInstalled) localCounts.installed += 1;
    else localCounts.not_installed += 1;
    if (ls.compatible) localCounts.compatible += 1;
  }

  const groupsEl = $('market-filter-groups');
  groupsEl.replaceChildren();

  if ((cat.sources || []).length > 1) {
    renderMarketFilterGroup(
      groupsEl,
      'sources',
      'market_current_source',
      cat.sources.map((s) => ({ id: s.id, label: s.name || s.id, count: s.plugin_count })),
      f.sourceId ? [f.sourceId] : [],
      (id, checked) => {
        f.sourceId = checked ? id : '';
        f.page = 1;
        renderMarketBrowseView();
      },
    );
  }

  const toggleArr = (field) => (id, checked) => {
    if (checked) f[field] = [...new Set([...f[field], id])];
    else f[field] = f[field].filter((x) => x !== id);
    if (field === 'statuses' && !f.statuses.length) f.statuses = ['active'];
    f.page = 1;
    renderMarketBrowseView();
  };

  renderMarketFilterGroup(
    groupsEl,
    'local',
    'market_local_filter_group',
    MARKET_LOCAL_FILTERS.map((item) => ({ id: item.id, label: t(item.key), count: localCounts[item.id] })),
    f.localStates,
    toggleArr('localStates'),
  );
  renderMarketFilterGroup(
    groupsEl,
    'categories',
    'category',
    MARKET_CATEGORIES.map((c) => ({ id: c.id, label: marketCategoryLabel(c.id), count: catCounts.get(c.id) || 0 })),
    f.categories,
    toggleArr('categories'),
  );
  renderMarketFilterGroup(
    groupsEl,
    'tiers',
    'market_trust_tier',
    MARKET_TRUST_TIERS.map((tr) => ({ id: tr.id, label: marketTrustLabel(tr.id), count: tierCounts.get(tr.id) || 0 })),
    f.tiers,
    toggleArr('tiers'),
  );
  renderMarketFilterGroup(
    groupsEl,
    'statuses',
    'market_listing_status',
    MARKET_STATUSES.map((st) => ({ id: st.id, label: marketStatusLabel(st.id), count: statusCounts.get(st.id) || 0 })),
    f.statuses,
    toggleArr('statuses'),
    { lockLast: true },
  );
  const tagFacets = collectMarketTagFacets(plugins, 20);
  if (tagFacets.length) {
    renderMarketFilterGroup(
      groupsEl,
      'tags',
      'market_tags_group',
      tagFacets.map((tf) => ({ id: tf.tag, label: marketTagLabel(tf.tag), count: tf.count })),
      f.tags,
      toggleArr('tags'),
    );
  }
  if (!groupsEl.childElementCount) {
    groupsEl.append(element('p', 'market_no_matching_filters', { class: 'hint' }));
  }

  const matched = filterAndSortMarketPlugins(plugins);
  const paged = paginateMarketItems(matched, f.page);
  f.page = paged.page;

  if ($('market-result-count')) {
    $('market-result-count').textContent = t('market_result_summary', {
      0: plugins.length,
      1: matched.length,
    });
  }

  const chipsEl = $('market-active-chips');
  const nextChipKeys = new Set();
  chipsEl.replaceChildren();
  const addChip = (label, onRemove) => {
    nextChipKeys.add(label);
    const cls = lastMarketChipKeys.has(label) ? 'market-filter-chip' : 'market-filter-chip is-entering';
    chipsEl.append(rawButton(`${label} ×`, () => {
      onRemove();
      f.page = 1;
      renderMarketBrowseView();
    }, cls));
  };
  if (f.q.trim()) addChip(`${t('market_chip_keyword')}: ${f.q.trim()}`, () => { f.q = ''; });
  if (f.sourceId) addChip(`${t('market_current_source')}: ${f.sourceId}`, () => { f.sourceId = ''; });
  for (const ls of f.localStates) {
    const def = MARKET_LOCAL_FILTERS.find((x) => x.id === ls);
    addChip(def ? t(def.key) : ls, () => { f.localStates = f.localStates.filter((x) => x !== ls); });
  }
  for (const c of f.categories) addChip(marketCategoryLabel(c), () => { f.categories = f.categories.filter((x) => x !== c); });
  for (const tr of f.tiers) addChip(marketTrustLabel(tr), () => { f.tiers = f.tiers.filter((x) => x !== tr); });
  if (!(f.statuses.length === 1 && f.statuses[0] === 'active')) {
    for (const st of f.statuses) {
      addChip(marketStatusLabel(st), () => {
        f.statuses = f.statuses.filter((x) => x !== st);
        if (!f.statuses.length) f.statuses = ['active'];
      });
    }
  }
  for (const tg of f.tags) addChip(marketTagLabel(tg), () => { f.tags = f.tags.filter((x) => x !== tg); });
  lastMarketChipKeys = nextChipKeys;

  const grid = $('market-plugin-grid');
  const empty = $('market-browse-empty');
  grid.replaceChildren();
  empty.replaceChildren();
  if (paged.items.length) {
    grid.hidden = false;
    empty.hidden = true;
    for (const p of paged.items) grid.append(renderMarketPluginCard(p));
  } else {
    grid.hidden = true;
    empty.hidden = false;
    empty.append(
      element('h3', 'market_no_plugins_matched'),
      element('p', 'market_try_adjusting_filters', { class: 'hint' }),
      button('market_reset_filters', () => {
        m.filters = defaultMarketFilters();
        m.filterQuery = '';
        renderMarketBrowseView();
      }),
    );
  }

  const pagEl = $('market-pagination');
  pagEl.replaceChildren();
  if (paged.totalPages > 1) {
    const left = element('div', null, { class: 'market-pagination-side' });
    const center = element('div', null, { class: 'market-pagination-center' });
    const right = element('div', null, { class: 'market-pagination-side' });
    const firstBtn = button('market_first_page', () => {
      f.page = 1;
      renderMarketBrowseView();
    });
    firstBtn.disabled = paged.page <= 1;
    const prevBtn = button('market_prev_page', () => {
      f.page = Math.max(1, paged.page - 1);
      renderMarketBrowseView();
    });
    prevBtn.disabled = paged.page <= 1;
    const nextBtn = button('market_next_page', () => {
      f.page = Math.min(paged.totalPages, paged.page + 1);
      renderMarketBrowseView();
    });
    nextBtn.disabled = paged.page >= paged.totalPages;
    const lastBtn = button('market_last_page', () => {
      f.page = paged.totalPages;
      renderMarketBrowseView();
    });
    lastBtn.disabled = paged.page >= paged.totalPages;
    const pageInput = rawElement('input', null, {
      type: 'text',
      inputmode: 'numeric',
      pattern: '[0-9]*',
      maxlength: '6',
      value: String(paged.page),
      class: 'market-page-input',
      'aria-label': t('market_page_indicator', { 0: paged.page, 1: paged.totalPages }),
    });
    const commitPage = () => {
      const parsed = Number.parseInt(pageInput.value, 10);
      if (!Number.isFinite(parsed)) {
        pageInput.value = String(paged.page);
        return;
      }
      f.page = Math.min(paged.totalPages, Math.max(1, parsed));
      if (f.page === paged.page) pageInput.value = String(paged.page);
      else renderMarketBrowseView();
    };
    pageInput.addEventListener('change', commitPage);
    pageInput.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        commitPage();
      }
    });
    left.append(firstBtn, prevBtn);
    center.append(pageInput, rawElement('span', `/ ${paged.totalPages}`, {
      class: 'market-page-total mono hint',
    }));
    right.append(nextBtn, lastBtn);
    pagEl.append(left, center, right);
  }
}

function renderMarketDetailSection(titleKey, contentNode) {
  const sec = element('section', null, { class: 'panel market-detail-section' });
  sec.append(element('h3', titleKey), contentNode);
  return sec;
}

function renderMarketDetailView() {
  const container = $('market-detail-content');
  const sourcesBar = $('market-detail-sources');
  if (!container || !sourcesBar) return;
  container.replaceChildren();
  sourcesBar.replaceChildren();

  const m = state.market;
  const backBtn = $('market-detail-back');
  if (backBtn) {
    backBtn.textContent = m.lastDetailOrigin?.view === 'bundle'
      ? t('market_back_to_bundle')
      : t('market_back_to_list');
  }
  const rawPlugin = (m.catalog?.plugins || []).find((p) => p.namespace === m.detailNamespace);
  if (!rawPlugin) {
    sourcesBar.hidden = true;
    const box = element('div', null, { class: 'panel market-state-box' });
    box.append(
      element('h3', 'market_plugin_not_found'),
      button('market_back_to_list', () => setMarketView('browse')),
    );
    container.append(box);
    return;
  }

  const plugin = resolveMarketPluginVariant(rawPlugin, m.detailSourceId);
  const variants = rawPlugin.available_sources || [];
  if (variants.length > 1) {
    sourcesBar.hidden = false;
    sourcesBar.append(element('span', 'market_switch_source_label', { class: 'hint' }));
    const sw = element('div', null, { class: 'segmented-switch' });
    for (const v of variants) {
      const active = v.source_id === plugin.source_id;
      const btn = rawButton(`${v.source_name || v.source_id} (${marketTrustLabel(v.trust_tier)})`, () => {
        m.selectedSourceByPlugin.set(plugin.namespace, v.source_id);
        persistMarketSourcePreferences().catch(notifyError);
        loadMarketDetail(plugin.namespace, v.source_id).catch(notifyError);
      }, active ? 'active' : '');
      btn.setAttribute('aria-pressed', String(active));
      sw.append(btn);
    }
    sourcesBar.append(sw);
    syncSegmentedIndicator(sw, { immediate: true });
  } else {
    sourcesBar.hidden = true;
  }

  const cacheKey = `${plugin.source_id}:${plugin.namespace}`;
  const detail = m.detailCache.get(cacheKey) || null;
  const latest = detail?.latest || plugin.latest || {};
  const localState = marketLocalPluginState(plugin);

  const headerCard = element('section', null, { class: 'panel market-detail-header-card' });
  const headRow = element('div', null, { class: 'market-detail-head' });
  const headCopy = element('div', null, { class: 'market-detail-title-wrap' });
  headCopy.append(
    rawElement('h2', detail?.name || plugin.name),
    rawElement(
      'p',
      `${plugin.namespace} ${t('market_by_author', { 0: plugin.author || t('market_unknown_author') })} · v${latest.version || '?'}(${latest.svn ?? '?'})` +
      (plugin.license ? ` · ${plugin.license}` : ''),
      { class: 'mono hint' },
    ),
  );
  headRow.append(headCopy, renderMarketTrustBadge(plugin, true));
  headerCard.append(headRow);

  headerCard.append(rawElement('p', plugin.summary || t('market_no_summary'), { class: 'market-detail-summary' }));

  const flagsRow = element('div', null, { class: 'market-flags-row' });
  for (const cat of plugin.categories || [plugin.category]) {
    flagsRow.append(rawElement('span', marketCategoryLabel(cat), { class: 'market-tag' }));
  }
  for (const tag of (plugin.tags || []).filter((tg) => !isMarketCategoryTag(tg))) {
    flagsRow.append(rawElement('span', marketTagLabel(tag), { class: 'market-tag' }));
  }
  if (plugin.status !== 'active') {
    flagsRow.append(rawElement('span', marketStatusLabel(plugin.status), {
      class: `market-flag ${plugin.status === 'blocked' ? 'is-danger' : 'is-warning'}`,
    }));
  }
  if (localState.local) {
    flagsRow.append(rawElement(
      'span',
      localState.isSource
        ? t('market_source_occupied')
        : t('market_local_version_badge', { 0: localState.local.version, 1: localState.local.svn }),
      { class: 'market-flag is-accent' },
    ));
  }
  if (latest.features?.has_webui) flagsRow.append(element('span', 'market_flag_has_webui', { class: 'market-flag' }));
  if (latest.features?.has_menu) flagsRow.append(element('span', 'market_flag_has_menu', { class: 'market-flag' }));
  if (latest.features?.has_schedule) flagsRow.append(element('span', 'market_flag_has_schedule', { class: 'market-flag' }));
  if (latest.audit?.has_binaries) flagsRow.append(element('span', 'market_flag_has_binaries', { class: 'market-flag is-warning' }));
  appendMarketSvnRequirement(flagsRow, latest, localState.compatible);
  headerCard.append(flagsRow);

  if (plugin.status !== 'active' && plugin.status_reason) {
    headerCard.append(rawElement('p', plugin.status_reason, { class: 'opk-errors' }));
  }

  const actionBar = element('div', null, { class: 'market-detail-actions' });
  const activeTask = activeMarketTaskForPlugin(plugin.namespace);
  if (plugin.status === 'blocked') {
    const b = button('market_status_blocked', () => {});
    b.disabled = true;
    actionBar.append(b);
  } else if (localState.isSource) {
    const b = button('market_source_occupied', () => {});
    b.disabled = true;
    actionBar.append(b);
  } else {
    const { installable } = collectMarketDependencyChain(plugin, latest);
    if (activeTask) {
      const downloadingBtn = button('market_downloading', () => {});
      downloadingBtn.disabled = true;
      actionBar.append(downloadingBtn);
    } else if (localState.stagedItem) {
      actionBar.append(button('market_in_draft_review', () => scrollToMarketPendingChanges(), 'primary'));
    } else if (localState.isUpdatable) {
      actionBar.append(button('market_action_update', () => installMarketPluginVersion(plugin, latest), 'primary'));
    } else if (localState.isInstalled) {
      actionBar.append(button('market_action_reinstall', () => installMarketPluginVersion(plugin, latest)));
    } else {
      const key = installable.length ? 'market_action_install_with_deps' : 'market_action_install';
      actionBar.append(button(key, () => installMarketPluginVersion(plugin, latest), 'primary'));
    }
    if (localState.local && !localState.isSource && localState.local.opk_paths.length) {
      actionBar.append(button('market_action_uninstall', () => uninstallMarketPlugin(plugin), 'danger'));
    }
  }

  const linksObj = detail?.links || plugin.links || {};
  const linkDefs = [
    ['homepage', 'market_link_homepage'],
    ['repository', 'market_source_repo'],
    ['docs', 'market_link_docs'],
    ['issues', 'market_link_issues'],
    ['forum', 'market_link_forum'],
  ];
  for (const [field, key] of linkDefs) {
    const url = safeMarketHttpsUrl(linksObj[field]);
    if (url) {
      actionBar.append(element('a', key, {
        href: url,
        target: '_blank',
        rel: 'noopener noreferrer',
        class: 'button-link',
      }));
    }
  }
  headerCard.append(actionBar);
  container.append(headerCard);

  if (m.detailLoading) {
    container.append(element('div', 'market_loading_detail', { class: 'panel market-detail-section hint' }));
  } else if (m.detailError) {
    const errWrap = element('div', null);
    errWrap.append(
      rawElement('p', m.detailError, { class: 'opk-errors' }),
      button('retry', () => loadMarketDetail(plugin.namespace, plugin.source_id, { force: true })),
    );
    container.append(renderMarketDetailSection('market_detail_load_failed', errWrap));
  }

  const descText = (detail?.description && detail.description.trim()) || plugin.summary || t('market_no_summary');
  container.append(renderMarketDetailSection('description', rawElement('p', descText, { class: 'market-detail-description' })));

  if (detail?.maintainers?.length) {
    const ul = element('ul', null, { class: 'market-info-list' });
    for (const maint of detail.maintainers) {
      const li = element('li');
      li.append(rawElement('strong', maint.name || t('market_unknown_author')));
      if (maint.github) {
        li.append(' · ', rawElement('a', `@${maint.github}`, {
          href: `https://github.com/${encodeURIComponent(maint.github)}`,
          target: '_blank',
          rel: 'noopener noreferrer',
        }));
      } else if (safeMarketHttpsUrl(maint.url)) {
        li.append(' · ', rawElement('a', maint.url, {
          href: maint.url,
          target: '_blank',
          rel: 'noopener noreferrer',
        }));
      }
      ul.append(li);
    }
    container.append(renderMarketDetailSection('market_maintainers', ul));
  }

  if (detail?.screenshots?.length) {
    const validScreens = detail.screenshots.map(safeMarketHttpsUrl).filter(Boolean);
    if (validScreens.length) {
      const shotGrid = element('div', null, { class: 'market-screenshot-grid' });
      validScreens.forEach((url, idx) => {
        const img = rawElement('img', null, {
          src: url,
          alt: `${plugin.name} ${idx + 1}`,
          loading: 'lazy',
          referrerpolicy: 'no-referrer',
        });
        img.addEventListener('error', () => img.remove());
        shotGrid.append(img);
      });
      container.append(renderMarketDetailSection('market_screenshots', shotGrid));
    }
  }

  const deps = latest.dependencies || { plugins: [], optional_plugins: [], conflicts: [], python: [] };
  const depsBox = element('div', null, { class: 'market-deps-box' });
  const hasAnyDeps =
    deps.plugins?.length || deps.optional_plugins?.length || deps.conflicts?.length || deps.python?.length;
  if (!hasAnyDeps) {
    depsBox.append(element('p', 'market_no_dependencies', { class: 'hint' }));
  } else {
    const installedMap = getMarketInstalledMap();
    const missingFixable = [];
    const list = element('ul', null, { class: 'market-info-list' });
    const appendDependencyName = (li, namespace, suffix) => {
      const target = findMarketPluginByNamespace(namespace, plugin.source_id) || findMarketPluginByNamespace(namespace);
      if (target && target.status !== 'blocked') {
        li.append(rawButton(namespace, () => {
          setMarketView('detail', { namespace: target.namespace, sourceId: target.source_id });
        }, 'market-dep-link'));
      } else {
        li.append(namespace);
      }
      if (suffix) li.append(suffix);
    };
    for (const req of deps.plugins || []) {
      const inst = installedMap.get(req.namespace);
      const ok = inst && (!req.min_svn || inst.svn >= req.min_svn) && (!req.max_svn || inst.svn <= req.max_svn);
      if (!ok && findMarketPluginByNamespace(req.namespace, plugin.source_id)) missingFixable.push(req.namespace);
      const suffix = (req.min_svn ? ` (SVN >= ${req.min_svn})` : '') +
        (req.reason ? ` — ${req.reason}` : '');
      const li = rawElement('li');
      li.append(`${t('market_dep_required')}: `);
      appendDependencyName(li, req.namespace, suffix);
      li.append(' ', element('span', ok ? 'market_dep_satisfied' : 'market_dep_missing', {
        class: `market-flag ${ok ? 'is-success' : 'is-warning'}`,
      }));
      list.append(li);
    }
    for (const opt of deps.optional_plugins || []) {
      const suffix = (opt.min_svn ? ` (SVN >= ${opt.min_svn})` : '') +
        (opt.reason ? ` — ${opt.reason}` : '');
      const li = rawElement('li');
      li.append(`${t('market_dep_optional')}: `);
      appendDependencyName(li, opt.namespace, suffix);
      list.append(li);
    }
    for (const conf of deps.conflicts || []) {
      const hit = installedMap.has(conf.namespace);
      const li = rawElement('li');
      li.append(`${t('market_dep_conflict')}: `);
      appendDependencyName(li, conf.namespace, conf.reason ? ` — ${conf.reason}` : '');
      if (hit) li.append(' ', element('span', 'market_conflict_detected', { class: 'market-flag is-danger' }));
      list.append(li);
    }
    for (const py of deps.python || []) {
      const line = `Python: ${py.package}` +
        (py.import_name && py.import_name !== py.package ? ` (import ${py.import_name})` : '') +
        (py.specifier ? ` ${py.specifier}` : '') +
        (py.optional ? ` · ${t('market_optional_tag')}` : '') +
        (py.reason ? ` — ${py.reason}` : '');
      list.append(rawElement('li', line));
    }
    depsBox.append(list);
    if (missingFixable.length) {
      depsBox.append(button(
        'market_install_missing_deps_one_click',
        () => installMarketNamespaces(missingFixable, plugin.source_id),
        'primary',
      ));
    }
  }
  container.append(renderMarketDetailSection('market_dependencies_title', depsBox));

  const releases = detail?.versions?.length ? detail.versions : (plugin.versions || []);
  const versions = m.config?.allow_prerelease ? releases : releases.filter((v) => v.channel !== 'beta');
  if (versions.length) {
    const vList = element('ul', null, { class: 'market-version-list' });
    for (const ver of versions) {
      const li = element('li', null, { class: 'market-version-item' });
      const vHead = element('div', null, { class: 'market-version-head' });
      vHead.append(
        rawElement('strong', `v${ver.version || ver.tag || '?'}`, { class: 'mono' }),
        rawElement('span', ver.channel === 'beta' ? 'beta' : 'stable', { class: 'market-flag' }),
        rawElement('span', `SVN ${ver.svn ?? '?'}`, { class: 'mono hint' }),
      );
      if (ver.published_at) vHead.append(rawElement('span', formatMarketDate(ver.published_at), { class: 'hint' }));

      const vActions = element('div', null, { class: 'market-version-actions' });
      const versionTask = activeMarketTaskForPlugin(plugin.namespace, ver.tag);
      if (versionTask) {
        const downloadingBtn = button('market_downloading', () => {});
        downloadingBtn.disabled = true;
        vActions.append(downloadingBtn);
      } else if (plugin.status !== 'blocked' && !localState.isSource && ver.asset?.sha256) {
        let btnKey = 'market_install_this_version';
        if (localState.local && typeof ver.svn === 'number') {
          if (ver.svn < localState.local.svn) btnKey = 'market_rollback_to_version';
          else if (ver.svn === localState.local.svn) btnKey = 'market_action_reinstall';
          else btnKey = 'market_action_update';
        }
        vActions.append(button(btnKey, () => installMarketPluginVersion(plugin, ver)));
      }
      const assetUrl = safeMarketHttpsUrl(ver.asset?.origin_url);
      if (assetUrl) {
        vActions.append(element('a', 'market_release_asset', {
          href: assetUrl,
          target: '_blank',
          rel: 'noopener noreferrer',
          class: 'button-link',
        }));
      }
      vHead.append(vActions);
      li.append(vHead);
      if (ver.changelog) li.append(rawElement('p', ver.changelog, { class: 'market-version-changelog' }));
      vList.append(li);
    }
    container.append(renderMarketDetailSection('market_version_history', vList));
  }

  const auditList = element('ul', null, { class: 'market-info-list' });
  auditList.append(
    rawElement('li', `${t('market_audit_ci')}: ${latest.audit?.ci_passed ? t('market_ci_passed') : t('market_ci_not_passed')}`),
    rawElement('li', `${t('market_audit_checked_at')}: ${formatMarketDateTime(latest.audit?.checked_at)}`),
    rawElement(
      'li',
      `${t('market_audit_binaries')}: ${
        latest.audit?.has_binaries ? (latest.audit.binary_files?.join(', ') || t('market_yes')) : t('market_none')
      }`,
    ),
    rawElement('li', `${t('market_asset_filename')}: ${latest.asset?.filename || t('market_unknown')}`),
    rawElement('li', `${t('market_asset_size')}: ${formatBytes(latest.asset?.size || 0)}`),
  );
  const shaLi = element('li');
  shaLi.append(
    'SHA-256: ',
    rawElement('code', shortMarketHash(latest.asset?.sha256), {
      class: 'mono',
      title: latest.asset?.sha256 || '',
    }),
  );
  auditList.append(shaLi);
  container.append(renderMarketDetailSection('market_security_audit', auditList));
}

function renderMarketAboutView() {
  const container = $('market-about-content');
  if (!container) return;
  container.replaceChildren();
  const cat = state.market.catalog;

  const hero = element('section', null, { class: 'panel market-detail-section market-about-hero' });
  hero.append(
    rawElement('img', null, { src: '/static/logo.png', alt: 'OlivOS', width: '48', height: '48' }),
    element('div', null, { class: 'market-about-title' }),
  );
  hero.lastElementChild.append(
    element('h2', 'market_about_heading'),
    element('p', 'market_about_description', { class: 'hint' }),
  );
  container.append(hero);

  const quoteCard = element('section', null, { class: 'panel market-detail-section' });
  const bq = element('blockquote', null, { class: 'market-quote' });
  bq.append(
    rawElement('p', '世界是属于每一个人的。要创造一个充满逻辑并尊重每一个人的世界。'),
    rawElement(
      'footer',
      '——А. Бабуров, А. Гутнов, И. Лежава и др. 《Новый элемент расселения: на пути к новому городу》 . Москва: Стройиздат, A.D. 1966.',
    ),
  );
  quoteCard.append(bq);
  container.append(quoteCard);

  const sourcesList = element('ul', null, { class: 'market-info-list' });
  for (const src of cat?.sources || []) {
    const statusText = src.stale
      ? t('market_showing_cached_data')
      : (src.ok ? t('status_ok') : (src.error || t('status_error')));
    sourcesList.append(rawElement(
      'li',
      `${src.name || src.id} (${src.id}) · ${t('priority')} ${src.priority} · ` +
      `${src.plugin_count} ${t('plugins')} · ${formatMarketDateTime(src.generated_at)} · [${statusText}]`,
    ));
  }
  container.append(renderMarketDetailSection('market_sources_list', sourcesList));

  const linksWrap = element('div', null, { class: 'market-detail-actions' });
  const aboutLinks = [
    ['https://plugin.olivos.run/', 'olivos_plugin_market'],
    ['https://github.com/OlivOS-Team/OlivOSPluginHub', 'market_github_hub_repo'],
    ['https://github.com/OlivOS-Team/OlivOSPluginHub#readme', 'market_submit_guide'],
    ['https://forum.olivos.run/', 'community_forum'],
  ];
  for (const [href, key] of aboutLinks) {
    linksWrap.append(element('a', key, {
      href,
      target: '_blank',
      rel: 'noopener noreferrer',
      class: 'button-link',
    }));
  }
  container.append(renderMarketDetailSection('market_related_links', linksWrap));
}

function renderMarketPage() {
  if (!$('market-workbench')) return;
  renderMarketTopbar();
  renderMarketAlertBanner();
  renderMarketTasksPanel();

  const m = state.market;
  const stateBox = $('market-state-box');
  const views = {
    home: $('market-view-home'),
    browse: $('market-view-browse'),
    bundles: $('market-view-bundles'),
    bundle: $('market-view-bundle'),
    detail: $('market-view-detail'),
    about: $('market-view-about'),
  };

  if (!m.catalog && m.view !== 'about') {
    for (const node of Object.values(views)) {
      if (node) node.hidden = true;
    }
    stateBox.hidden = false;
    stateBox.replaceChildren();
    if (m.loading) {
      stateBox.append(element('p', 'market_loading_catalog'));
    } else if (m.error) {
      const nodes = [
        element('h3', 'market_load_failed'),
        rawElement('p', m.error, { class: 'opk-errors' }),
      ];
      const details = (m.errorDetails || []).filter((item) => item && item !== m.error);
      if (details.length) {
        nodes.push(opkMessages(details, 'opk-errors market-error-details'));
      }
      nodes.push(button('retry', () => loadMarketCatalog({ refresh: true }), 'primary'));
      stateBox.append(...nodes);
    } else {
      stateBox.append(
        element('p', 'market_loading_catalog'),
        button('market_refresh', () => loadMarketCatalog({ refresh: false }), 'primary'),
      );
    }
    return;
  }

  stateBox.hidden = true;
  for (const [name, node] of Object.entries(views)) {
    if (node) node.hidden = name !== m.view;
  }
  if (m.view === 'home') renderMarketHomeView();
  else if (m.view === 'browse') renderMarketBrowseView();
  else if (m.view === 'bundles') renderMarketBundlesView();
  else if (m.view === 'bundle') renderMarketBundleDetailView();
  else if (m.view === 'detail') renderMarketDetailView();
  else if (m.view === 'about') renderMarketAboutView();
}

function renderMarketProbeResultsInDialog() {
  const box = $('market-cfg-probe-results');
  if (!box) return;
  box.replaceChildren();
  const mode = $('market-cfg-download-mode')?.value || currentMarketDownloadMode();
  const probes = currentMarketProbes(mode);
  const mirrors = state.market.catalog?.mirrors?.mirrors || [];
  for (const m of mirrors) {
    const p = probes[m.id];
    const badge = element('span', null, { class: `market-flag ${p?.ok ? 'is-success' : (p ? 'is-danger' : '')}` });
    badge.textContent = p
      ? `${m.name}: ${p.ok ? `${Math.round(p.rtt_ms)}ms` : p.error}`
      : `${m.name}: ${t('market_not_probed')}`;
    box.append(badge);
  }
}

function renderMarketSettingsSourcesRows() {
  const container = $('market-cfg-sources-rows');
  if (!container) return;
  container.replaceChildren();
  state.market.settingsDraftSources.forEach((src, idx) => {
    const card = element('div', null, { class: 'opk-card market-source-edit-card' });
    const head = element('div', null, { class: 'market-source-edit-head' });
    head.append(rawElement('strong', src.builtin ? `${src.id} (${t('market_builtin_source')})` : (src.id || t('market_custom_source'))));
    if (!src.builtin) {
      head.append(button('delete', () => {
        state.market.settingsDraftSources.splice(idx, 1);
        renderMarketSettingsSourcesRows();
      }, 'danger'));
    }
    card.append(head);

    const grid = element('div', null, { class: 'form-grid' });
    const makeInput = (labelKey, val, onChange, attrs = {}) => {
      const lbl = element('label');
      lbl.append(element('span', labelKey));
      const inp = rawElement('input', null, attrs);
      inp.value = val ?? '';
      inp.addEventListener('input', () => onChange(inp.value));
      lbl.append(inp);
      return lbl;
    };
    const idField = makeInput('ID', src.id, (v) => { src.id = v.trim(); }, { required: '' });
    if (src.builtin) idField.querySelector('input').disabled = true;
    grid.append(
      idField,
      makeInput('market_source_name', src.name, (v) => { src.name = v; }, { required: '' }),
      makeInput('URL (HTTPS)', src.url, (v) => { src.url = v.trim(); }, { type: 'url', required: '' }),
      makeInput('priority', String(src.priority ?? 100), (v) => { src.priority = Number.parseInt(v, 10) || 0; }, { type: 'number' }),
    );
    card.append(grid);

    const fbLabel = element('label');
    fbLabel.append(element('span', 'market_source_fallbacks'));
    const fbInput = rawElement('textarea', null, { rows: '2', placeholder: 'https://...' });
    fbInput.value = (src.fallback_urls || []).join('\n');
    fbInput.addEventListener('input', () => {
      src.fallback_urls = fbInput.value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    });
    fbLabel.append(fbInput);
    card.append(fbLabel);

    const checks = element('div', null, { class: 'toolbar' });
    const enLbl = element('label', null, { class: 'check' });
    const enChk = rawElement('input', null, { type: 'checkbox' });
    enChk.checked = src.enabled !== false;
    enChk.addEventListener('change', () => { src.enabled = enChk.checked; });
    enLbl.append(enChk, element('span', 'market_source_enabled'));

    const privLbl = element('label', null, { class: 'check' });
    const privChk = rawElement('input', null, { type: 'checkbox' });
    privChk.checked = Boolean(src.allow_private_network);
    privChk.addEventListener('change', () => { src.allow_private_network = privChk.checked; });
    privLbl.append(privChk, element('span', 'market_allow_private_network'));

    const proxyLbl = element('label', null, { class: 'check' });
    const proxyChk = rawElement('input', null, { type: 'checkbox' });
    proxyChk.checked = src.allow_proxy_rewrite === undefined
      ? Boolean(src.builtin)
      : Boolean(src.allow_proxy_rewrite);
    proxyChk.addEventListener('change', () => { src.allow_proxy_rewrite = proxyChk.checked; });
    proxyLbl.append(proxyChk, element('span', 'market_allow_proxy_rewrite'));
    checks.append(enLbl, privLbl, proxyLbl);
    card.append(checks);
    card.append(element('p', 'market_allow_proxy_rewrite_hint', { class: 'hint' }));

    container.append(card);
  });
}

function renderMarketSettingsDialog() {
  const dlg = $('plugin-market-settings-dialog');
  if (!dlg) return;
  const cfg = state.market.persistedConfig || state.market.config;
  if (!cfg) return;

  const note = $('market-settings-override-note');
  const overrides = state.market.overrides || {};
  const overrideParts = [];
  if (overrides.download_mode) overrideParts.push(`OLIVOS_MARKET_DOWNLOAD_MODE=${overrides.download_mode}`);
  if (overrides.provider_source_url) overrideParts.push(`OLIVOS_MARKET_PROVIDER_SOURCE_URL=${overrides.provider_source_url}`);
  note.hidden = overrideParts.length === 0;
  note.textContent = overrideParts.length ? t('market_env_overrides_active', { 0: overrideParts.join(', ') }) : '';

  $('market-cfg-download-mode').value = cfg.download_mode || 'frontend';
  $('market-cfg-prerelease').checked = Boolean(cfg.allow_prerelease);
  $('market-cfg-suggest-fallback').checked = cfg.auto_suggest_fallback !== false;

  const targetSelect = $('market-cfg-target-dir');
  targetSelect.replaceChildren();
  opkFolderOptions(targetSelect, cfg.default_target_dir || '', state.opk.inventory, false);

  const strategy = cfg.mirror?.strategy || 'auto';
  $('market-cfg-mirror-strategy').value = strategy;
  const mirrorSel = $('market-cfg-mirror-selected');
  mirrorSel.replaceChildren();
  mirrorSel.append(rawElement('option', t('market_auto_unspecified'), { value: '' }));
  for (const m of state.market.catalog?.mirrors?.mirrors || []) {
    mirrorSel.append(rawElement('option', `${m.name} (${m.id})`, { value: m.id }));
  }
  mirrorSel.value = cfg.mirror?.selected_id || '';
  $('market-cfg-selected-mirror-wrap').hidden = strategy !== 'manual';

  $('market-cfg-proxy-mode').value = cfg.backend_network?.proxy_mode || 'system';
  $('market-cfg-custom-proxy').value = cfg.backend_network?.custom_proxy || '';
  $('market-cfg-timeout').value = String(cfg.backend_network?.timeout_seconds ?? 30);
  $('market-cfg-frontend-timeout').value = String(cfg.frontend_network?.timeout_seconds ?? 30);
  $('market-cfg-custom-mirrors').value = (cfg.mirror?.custom_mirrors?.length)
    ? JSON.stringify(cfg.mirror.custom_mirrors, null, 2)
    : '';
  $('market-settings-error').hidden = true;
  $('market-settings-error').textContent = '';

  renderMarketProbeResultsInDialog();
  renderMarketSettingsSourcesRows();
}

async function openMarketSettingsDialog() {
  await loadMarketConfig();
  const base = state.market.persistedConfig || state.market.config;
  state.market.settingsDraftSources = clone(base?.sources || []).filter((s) => !s.ephemeral);
  renderMarketSettingsDialog();
  openDialogSmooth($('plugin-market-settings-dialog'));
}

async function saveMarketSettingsDialog(ev) {
  ev?.preventDefault();
  if (state.market.settingsSaving) return;
  const errEl = $('market-settings-error');
  errEl.hidden = true;
  errEl.textContent = '';

  let customMirrors = [];
  const rawMirrorsText = $('market-cfg-custom-mirrors').value.trim();
  if (rawMirrorsText) {
    try {
      const parsed = JSON.parse(rawMirrorsText);
      if (!Array.isArray(parsed)) throw new Error(t('market_custom_mirrors_must_be_array'));
      customMirrors = parsed;
    } catch (err) {
      errEl.textContent = err.message;
      errEl.hidden = false;
      return;
    }
  }

  const frontendTimeoutRaw = $('market-cfg-frontend-timeout').value.trim();
  const frontendTimeout = frontendTimeoutRaw === '' ? 30 : Number(frontendTimeoutRaw);
  if (!Number.isFinite(frontendTimeout) || frontendTimeout < 1 || frontendTimeout > 300) {
    errEl.textContent = t('market_frontend_timeout_invalid');
    errEl.hidden = false;
    return;
  }

  const nextConfig = {
    schema_version: 1,
    download_mode: $('market-cfg-download-mode').value,
    allow_prerelease: $('market-cfg-prerelease').checked,
    auto_suggest_fallback: $('market-cfg-suggest-fallback').checked,
    default_target_dir: $('market-cfg-target-dir').value,
    sources: state.market.settingsDraftSources,
    source_preferences: Object.fromEntries(state.market.selectedSourceByPlugin),
    mirror: {
      strategy: $('market-cfg-mirror-strategy').value,
      selected_id: $('market-cfg-mirror-selected').value,
      custom_mirrors: customMirrors,
    },
    backend_network: {
      proxy_mode: $('market-cfg-proxy-mode').value,
      custom_proxy: $('market-cfg-custom-proxy').value.trim(),
      timeout_seconds: Number($('market-cfg-timeout').value) || 30,
    },
    frontend_network: {
      timeout_seconds: frontendTimeout,
    },
  };

  state.market.settingsSaving = true;
  $('market-settings-save').disabled = true;
  try {
    const saved = await api('/api/plugins/market/config', {
      method: 'PUT',
      body: { revision: state.market.configRevision, config: nextConfig },
    });
    applyMarketConfig(saved);
    $('plugin-market-settings-dialog')?.close();
    notify(t('market_settings_saved'), { kind: 'success' });
    await loadMarketCatalog({ refresh: true });
  } catch (err) {
    if (!err.authHandled && !err.authObsolete) {
      errEl.textContent = err.message || t('operation_failed');
      errEl.hidden = false;
    }
  } finally {
    state.market.settingsSaving = false;
    $('market-settings-save').disabled = false;
  }
}

for (const node of document.querySelectorAll('[data-market-view]')) {
  bind(node.id, () => setMarketView(node.dataset.marketView));
}
if ($('market-mode-frontend')) bind('market-mode-frontend', () => setMarketDownloadMode('frontend'));
if ($('market-mode-backend')) bind('market-mode-backend', () => setMarketDownloadMode('backend'));
if ($('market-probe-btn')) bind('market-probe-btn', () => runMarketProbeAction());
if ($('market-cfg-probe-btn')) {
  bind('market-cfg-probe-btn', () => runMarketProbeAction($('market-cfg-download-mode').value));
  bind('market-cfg-download-mode', renderMarketProbeResultsInDialog, 'change');
}
if ($('market-refresh-btn')) bind('market-refresh-btn', () => loadMarketCatalog({ refresh: true }));
if ($('market-check-update-btn')) bind('market-check-update-btn', () => checkMarketUpdates());
if ($('market-settings-btn')) bind('market-settings-btn', () => openMarketSettingsDialog());
if ($('market-review-draft')) bind('market-review-draft', () => openOpkBatch());
if ($('market-tasks-review')) bind('market-tasks-review', () => openOpkBatch());
if ($('market-tasks-clear')) {
  bind('market-tasks-clear', () => {
    for (const [tid, task] of state.market.tasks.entries()) {
      if (!marketTaskFinished(task)) continue;
      if (task.mode === 'backend') state.market.clearedTaskIds.add(tid);
      state.market.tasks.delete(tid);
    }
    renderMarketTasksPanel();
  });
}
if ($('market-hero-form')) {
  bind('market-hero-form', (ev) => {
    ev.preventDefault();
    state.market.filters = { ...defaultMarketFilters(), q: $('market-hero-search').value.trim() };
    setMarketView('browse');
  }, 'submit');
}
if ($('market-featured-refresh')) {
  bind('market-featured-refresh', () => refreshMarketShowcase('plugins'));
}
if ($('market-home-bundles-refresh')) {
  bind('market-home-bundles-refresh', () => refreshMarketShowcase('bundles'));
}
if ($('market-featured-all')) bind('market-featured-all', () => setMarketView('browse'));
if ($('market-home-bundles-all')) bind('market-home-bundles-all', () => setMarketView('bundles'));
if ($('market-browse-search-form')) {
  bind('market-browse-search-form', (ev) => {
    ev.preventDefault();
    state.market.filters.q = $('market-browse-search').value.trim();
    state.market.filters.page = 1;
    renderMarketBrowseView();
  }, 'submit');
}
if ($('market-browse-search')) {
  bind('market-browse-search', (ev) => {
    state.market.filters.q = ev.currentTarget.value;
    state.market.filters.page = 1;
    renderMarketBrowseView();
  }, 'input');
}
if ($('market-filter-query')) {
  bind('market-filter-query', (ev) => {
    state.market.filterQuery = ev.currentTarget.value;
    renderMarketBrowseView();
  }, 'input');
}
if ($('market-filter-reset')) {
  bind('market-filter-reset', () => {
    state.market.filters = defaultMarketFilters();
    state.market.filterQuery = '';
    renderMarketBrowseView();
  });
}
if ($('market-mobile-filter-btn')) {
  bind('market-mobile-filter-btn', () => {
    state.market.mobileFiltersOpen = true;
    renderMarketBrowseView();
  });
}
if ($('market-filters-dialog')) {
  $('market-filters-dialog').addEventListener('close', () => {
    state.market.mobileFiltersOpen = false;
    $('market-mobile-filter-btn')?.setAttribute('aria-expanded', 'false');
  });
  $('market-filters-dialog').addEventListener('click', (event) => {
    if (event.target === event.currentTarget) closeDialogSmooth(event.currentTarget);
  });
}
if (typeof window !== 'undefined' && window.matchMedia) {
  const marketFilterMedia = window.matchMedia('(max-width: 900px)');
  marketFilterMedia.addEventListener?.('change', (event) => {
    if (!event.matches) {
      state.market.mobileFiltersOpen = false;
      const dialog = $('market-filters-dialog');
      if (dialog?.open) closeDialogSmooth(dialog, { immediate: true });
      $('market-mobile-filter-btn')?.setAttribute('aria-expanded', 'false');
    }
    if ($('market-view-browse') && !$('market-view-browse').hidden) renderMarketBrowseView();
  });
}
if ($('market-filters-close')) {
  bind('market-filters-close', () => closeDialogSmooth($('market-filters-dialog')));
}
if ($('market-filters-apply')) {
  bind('market-filters-apply', () => closeDialogSmooth($('market-filters-dialog')));
}
function closeMarketMoreActions({ immediate = false } = {}) {
  const actions = $('market-more-actions-btn')?.closest('.market-top-actions');
  if (!actions) return;
  const toggle = $('market-more-actions-btn');
  toggle?.setAttribute('aria-expanded', 'false');
  if (!actions.classList.contains('is-more-open') && !actions.classList.contains('is-more-closing')) return;
  actions.classList.remove('is-more-open');
  const ms = immediate || document.hidden ? 0 : motionMs(140);
  if (ms === 0 || window.matchMedia('(min-width: 641px)').matches) {
    cancelMotion(actions);
    actions.classList.remove('is-more-closing');
    return;
  }
  cancelMotion(actions);
  actions.classList.add('is-more-closing');
  const timer = window.setTimeout(() => {
    actions.classList.remove('is-more-closing');
    if (motionTimers.get(actions) === timer) motionTimers.delete(actions);
  }, ms + 24);
  motionTimers.set(actions, timer);
}
if ($('market-more-actions-btn')) {
  bind('market-more-actions-btn', () => {
    const actions = $('market-more-actions-btn')?.closest('.market-top-actions');
    if (!actions) return;
    if (actions.classList.contains('is-more-open')) {
      closeMarketMoreActions();
    } else {
      cancelMotion(actions);
      actions.classList.remove('is-more-closing');
      actions.classList.add('is-more-open');
      $('market-more-actions-btn')?.setAttribute('aria-expanded', 'true');
      syncSegmentedIndicator($('market-download-mode'), { immediate: true });
    }
  });
}
document.addEventListener('click', (event) => {
  const actions = $('market-more-actions-btn')?.closest('.market-top-actions');
  if (!actions || !actions.classList.contains('is-more-open')) return;
  const menu = $('market-more-actions-menu');
  const toggle = $('market-more-actions-btn');
  if (menu?.contains(event.target) || toggle?.contains(event.target)) return;
  closeMarketMoreActions();
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  const actions = $('market-more-actions-btn')?.closest('.market-top-actions');
  if (!actions?.classList.contains('is-more-open')) return;
  closeMarketMoreActions();
});
if ($('market-sort-select')) {
  bind('market-sort-select', () => {
    state.market.filters.sort = $('market-sort-select').value;
    state.market.filters.page = 1;
    renderMarketBrowseView();
  }, 'change');
}
if ($('market-update-all-btn')) bind('market-update-all-btn', () => installAllUpdatableMarketPlugins());
if ($('market-detail-back')) {
  bind('market-detail-back', () => {
    const origin = state.market.lastDetailOrigin;
    if (origin?.view === 'bundle' && origin.bundleId) {
      setMarketView('bundle', { bundleId: origin.bundleId, sourceId: origin.sourceId });
      return;
    }
    setMarketView(state.market.lastListView || 'browse');
  });
}
if ($('market-bundle-back')) {
  bind('market-bundle-back', () => setMarketView(state.market.lastBundleListView || 'bundles'));
}
if ($('market-cfg-mirror-strategy')) {
  bind('market-cfg-mirror-strategy', () => {
    $('market-cfg-selected-mirror-wrap').hidden = $('market-cfg-mirror-strategy').value !== 'manual';
  }, 'change');
}
if ($('market-cfg-add-source')) {
  bind('market-cfg-add-source', () => {
    state.market.settingsDraftSources.push({
      id: `custom-${state.market.settingsDraftSources.length + 1}`,
      name: '',
      url: 'https://',
      fallback_urls: [],
      builtin: false,
      enabled: true,
      priority: 100,
      allow_private_network: false,
      allow_proxy_rewrite: false,
    });
    renderMarketSettingsSourcesRows();
  });
}
if ($('plugin-market-settings-form')) {
  bind('plugin-market-settings-form', (ev) => saveMarketSettingsDialog(ev), 'submit');
}


function scheduleTimezoneLabel(zone) {
  if (!zone) return t('unknown');
  if (zone === 'UTC') return t('coordinated_universal_time');
  // 中文城市表只在中文界面使用；英文界面交给 Intl 生成当地时区名称。
  const useCityTable = window.OlivOSI18N?.getLanguage?.() === 'zh-CN';
  if (useCityTable && Object.hasOwn(timezoneCitiesZh, zone)) return timezoneCitiesZh[zone];
  try {
    const format = new Intl.DateTimeFormat(locale(), { timeZone: zone, timeZoneName: 'longGeneric' });
    const canonical = format.resolvedOptions().timeZone;
    if (useCityTable && Object.hasOwn(timezoneCitiesZh, canonical)) return timezoneCitiesZh[canonical];
    const name = format.formatToParts(0).find((part) => part.type === 'timeZoneName')?.value;
    if (!useCityTable) return name || t('timezone', { 0: zone });
    if (name && /[\u3400-\u9fff]/.test(name)) return name;
    return name ? t('utc_offset', { 0: name }) : t('timezone', { 0: zone });
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    return t('timezone', { 0: zone });
  }
}

function renderScheduleSettings(message = '') {
  const result = state.scheduleSettings;
  const settings = result?.settings;
  const select = $('plugin-schedule-timezone');
  const status = $('plugin-schedule-status');
  select.disabled = !settings?.revision || state.scheduleSaving;
  $('plugin-schedule-save').disabled = select.disabled || !select.value || select.value === settings.timezone;
  if (message || !settings) {
    status.textContent = message || t('reading_timezone_settings');
  } else if (settings.error) {
    status.textContent = settings.error;
  } else if (!result.active) {
    status.textContent = t('waiting_for_the_plugin_loader_to_report_the');
  } else {
    const active = result.active;
    const zone = active.effective_timezone;
    const current = active.error || t('active', {
      0: scheduleTimezoneLabel(zone),
      1: zone ? t('text_6', { 0: zone }) : '',
    });
    status.textContent = active.revision === settings.revision
      ? current : t('saved_settings_take_effect_after_reloading', { 0: current });
  }
}
function applyScheduleSettings(result, preserveDraft, forceChoices = false) {
  const select = $('plugin-schedule-timezone');
  const previous = state.scheduleSettings;
  const draft = preserveDraft && previous?.settings.revision && select.value !== previous.settings.timezone
    ? select.value : '';
  const selected = draft || result.settings.timezone || '';
  state.scheduleSettings = result;
  const choicesChanged = previous?.choices.length !== result.choices.length ||
    result.choices.some((zone, index) => zone !== previous?.choices[index]);
  if ((choicesChanged || selected !== select.value) && selectMenuState.select === select) closeSelectMenu(true);
  if (choicesChanged || forceChoices) {
    const zones = element('optgroup', null, { label: t('specified_timezone') });
    const aliases = [];
    for (const zone of result.choices) {
      const option = rawElement('option', scheduleTimezoneLabel(zone), { value: zone, 'data-detail': zone });
      if (zone === 'UTC' || Object.hasOwn(timezoneCitiesZh, zone)) zones.append(option);
      else aliases.push(option);
    }
    // 中文名称相同的候选中，优先显示 CLDR 直接命名的时区，再显示别名。
    zones.append(...aliases);
    select.replaceChildren(element('option', 'follow_system', { value: 'system' }), zones);
  }
  select.value = selected;
  if (draft && previous.settings.revision !== result.settings.revision) {
    // 保留编辑时的版本，避免后台刷新替用户接受另一标签页的改动。
    state.scheduleSettings = { ...result, settings: previous.settings };
    renderScheduleSettings(t('another_window_changed_the_timezone_reopen_the'));
  } else {
    renderScheduleSettings();
  }
}
async function loadScheduleSettings(preserveDraft = false) {
  const sequence = ++state.scheduleRequest;
  try {
    const result = await api('/api/plugins/schedule');
    if (sequence === state.scheduleRequest) applyScheduleSettings(result, preserveDraft);
  } catch (error) {
    if (sequence === state.scheduleRequest && !error.authHandled && !error.authObsolete) {
      renderScheduleSettings(t('failed_to_read_timezone_settings', { 0: error.message }));
    }
  }
}
async function saveScheduleSettings(event) {
  event.preventDefault();
  const sourcePage = state.page;
  const settings = state.scheduleSettings?.settings;
  const timezone = $('plugin-schedule-timezone').value;
  if (state.scheduleSaving || !settings?.revision || !timezone || timezone === settings.timezone) return;
  const generation = state.authGeneration;
  ++state.scheduleRequest;
  state.scheduleSaving = true;
  renderScheduleSettings(t('saving_timezone'));
  let message = '';
  try {
    const result = await api('/api/plugins/schedule', { method: 'PUT', body: { timezone, revision: settings.revision } });
    ++state.scheduleRequest;
    applyScheduleSettings(result, false);
    notify(t('timezone_settings_saved_they_take_effect_after'), { kind: 'success', page: sourcePage });
  } catch (error) {
    if (!error.authHandled && !error.authObsolete) {
      if (error.status === 409) await loadScheduleSettings();
      message = error.message;
    }
  } finally {
    if (generation === state.authGeneration) {
      state.scheduleSaving = false;
      renderScheduleSettings(message);
    }
  }
}
function renderTkBridgeSettings() {
  const settings = state.tkBridgeSettings;
  const panels = settings?.panels || [];
  const preview = state.tkBridge;
  if (preview && settings) {
    const panel = panels.find((entry) => entry.namespace === preview.panel.namespace && entry.event === preview.panel.event);
    if (settings.generation !== preview.generation || !panel?.available || !panel.enabled || panel.closing) {
      failTkPreview(preview, panel?.reason || t('the_panel_is_closed_open_it_again'));
    }
  }
  const availablePanels = panels.filter((panel) => panel.available);
  const error = settings?.error;
  const empty = $('tk-bridge-empty');
  $('tk-bridge-panel').hidden = !availablePanels.length;
  empty.hidden = !settings || availablePanels.length > 0;
  empty.textContent = error || t('no_gui_panels_can_be_converted_to_webui_right');
  empty.classList.toggle('danger', Boolean(error));
  if (error) empty.setAttribute('role', 'alert');
  else empty.removeAttribute('role');
  const rows = availablePanels.map((panel) => {
    const row = element('div', null, { class: 'toolbar' });
    row.dataset.tkNamespace = panel.namespace;
    row.dataset.tkEvent = panel.event;
    const toggle = element('input', null, { type: 'checkbox' });
    toggle.checked = panel.enabled;
    toggle.disabled = !settings.revision;
    const label = element('label');
    label.append(toggle, ` ${panel.title} / ${panel.namespace}`);
    const launch = tkPanelCanLaunch(panel)
      ? rawButton(tkPanelTitle(panel), () => openTkPreview(panel)) : null;
    toggle.addEventListener('change', async () => {
      const sequence = ++state.tkBridgeRequest;
      toggle.disabled = true;
      try {
        const result = await api('/api/tk_bridge/config', {
          method: 'PUT',
          body: { namespace: panel.namespace, event: panel.event, enabled: toggle.checked, revision: settings.revision },
        });
        if (sequence === state.tkBridgeRequest) {
          state.tkBridgeSettings = result;
          renderTkBridgeSettings();
        }
        await loadTkBridgeSettings();
      } catch (err) {
        if (sequence !== state.tkBridgeRequest) return;
        await loadTkBridgeSettings();
        notifyError(err);
      }
    });
    row.append(label);
    if (launch) row.append(launch);
    if (panel.closing || !panel.applied) {
      row.append(element('span', panel.closing || !panel.enabled ? 'reverting' : 'applying', { class: 'hint' }));
    }
    return row;
  });
  if (availablePanels.length && error) rows.unshift(rawElement('p', error, { class: 'danger', role: 'alert' }));
  $('tk-bridge-panels').replaceChildren(...rows);
  renderTkMenuStatus(state.menuNamespace);
  if (state.page === 'plugins' && !$('shell')?.hidden && Object.keys(state.plugins).length) {
    renderPlugins();
  }
  updateBackToTop();
}

function tkPanelCanLaunch(panel) {
  return panel.enabled && panel.applied && !panel.closing;
}

function tkPanelAction(panel) {
  if (tkPanelCanLaunch(panel)) return t('tk_preview');
  return t(!panel.enabled && panel.applied && !panel.closing && state.tkBridgeSettings.revision
    ? 'enable_tk_preview' : 'tk_preview_settings');
}

function tkPanelTitle(panel) {
  return t('text_2', { 0: panel.title, 1: t('tk_compatible') });
}

function focusTkPanelControl(panel) {
  const container = $('tk-bridge-panel');
  if (!container || container.hidden) return;
  container.scrollIntoView({
    behavior: reducedMotionQuery.matches ? 'auto' : 'smooth',
    block: 'nearest',
  });
  const rows = [...($('tk-bridge-panels')?.children || [])];
  const row = rows.find((item) => (
    item.dataset.tkNamespace === panel.namespace && item.dataset.tkEvent === panel.event
  ));
  row?.querySelector('input, button')?.focus({ preventScroll: true });
}
async function loadTkBridgeSettings() {
  const sequence = ++state.tkBridgeRequest;
  try {
    const result = await api('/api/tk_bridge');
    if (sequence !== state.tkBridgeRequest) return;
    state.tkBridgeSettings = result;
    renderTkBridgeSettings();
  } catch (error) {
    if (sequence === state.tkBridgeRequest) notifyError(error);
  }
}
function tkRequest(preview, op, fields = {}) {
  return api('/api/tk_bridge', {
    method: 'POST',
    body: { op, namespace: preview.panel.namespace, event: preview.panel.event, bridge_id: preview.id, ...fields },
  });
}
function finishTkPreview(release = true) {
  const preview = state.tkBridge;
  state.tkBridge = null;
  if (preview) clearInterval(preview.timer);
  if ($('tk-bridge-dialog').open) $('tk-bridge-dialog').close();
  $('tk-bridge-content').replaceChildren();
  if (release && preview?.id && state.token) tkRequest(preview, 'close').catch(notifyError);
}
function failTkPreview(preview, message) {
  if (preview.failed) return;
  preview.failed = true;
  clearInterval(preview.timer);
  $('tk-bridge-content').replaceChildren();
  $('tk-bridge-status').textContent = message;
  if (preview.id && state.token) {
    tkRequest(preview, 'close').catch(notifyError);
    preview.id = '';
  }
}
function renderTkSnapshot(preview, snapshot, sectionId) {
  const content = $('tk-bridge-content');
  const regions = [];
  let previousGroup;
  for (const section of snapshot.sections) {
    const previous = preview.regions.get(section.id);
    const data = JSON.stringify(section);
    if (!sectionId && section.group && section.group !== previousGroup) {
      regions.push(rawElement('h3', section.group));
    }
    previousGroup = section.group;
    if (previous?.data === data && previous.partial === Boolean(sectionId)) {
      regions.push(previous.region);
      continue;
    }
    const region = element('section');
    if (section.title) region.append(rawElement(section.group ? 'h4' : 'h3', section.title));
    if (section.type === 'label' || section.type === 'text') {
      region.append(rawElement(section.type === 'text' ? 'pre' : 'p', section.text));
      if (section.truncated) region.append(element('p', 'content_truncated', { class: 'hint' }));
    } else if (section.type === 'table') {
      const wrap = element('div', null, { class: 'table-wrap' });
      const table = element('table');
      const header = element('tr');
      for (const label of section.columns) header.append(rawElement('th', label, { scope: 'col' }));
      table.createTHead().append(header);
      const body = table.createTBody();
      for (const row of section.rows) {
        const cells = row.cells.map((value) => rawElement('td', value));
        if (row.has_children && cells.length) {
          cells[0].append(button('expand', () => refreshTkPreview(preview, { section_id: section.id, node_id: row.id })));
        }
        body.insertRow().append(...cells);
      }
      wrap.append(table);
      region.append(wrap);
      if (section.next_cursor) {
        region.append(button('next_page', () => refreshTkPreview(preview, {
          section_id: section.id, cursor: section.next_cursor,
        })));
      } else if (section.truncated && !sectionId) {
        region.append(button('view_this_table_separately', () => refreshTkPreview(preview, { section_id: section.id })));
      }
    }
    if (sectionId) {
      region.prepend(button('back_to_top', () => refreshTkPreview(preview, {})));
      previous?.region.replaceWith(region);
    }
    preview.regions.set(section.id, { region, data, partial: Boolean(sectionId) });
    regions.push(region);
  }
  if (!sectionId) {
    const focused = content.contains(document.activeElement) ? document.activeElement : null;
    content.replaceChildren(...regions);
    if (focused?.isConnected) focused.focus({ preventScroll: true });
  }
}
async function refreshTkPreview(preview, fields = null) {
  if (state.tkBridge !== preview || preview.busy || preview.failed || !preview.id) return;
  preview.busy = true;
  try {
    const paused = document.hidden || state.page !== 'plugins' || preview.detail;
    const op = fields !== null || !paused ? 'read' : 'renew';
    const params = fields ?? (op === 'read' && preview.revision ? { revision: preview.revision } : {});
    const result = await tkRequest(preview, op, params);
    if (state.tkBridge !== preview || preview.failed || !result.snapshot) return;
    if (fields?.section_id) preview.detail = true;
    else {
      preview.detail = false;
      preview.revision = result.snapshot.revision;
    }
    $('tk-bridge-status').textContent = t('read_only_preview_use_the_desktop_panel_or');
    renderTkSnapshot(preview, result.snapshot, fields?.section_id);
  } catch (error) {
    if (state.tkBridge !== preview || preview.failed) return;
    if (error.code === 'busy') return;
    if (error.code === 'data_changed') {
      preview.detail = true;
      preview.revision = '';
      preview.regions.clear();
      $('tk-bridge-content').replaceChildren(button('reload_first_page', () => refreshTkPreview(preview, {})));
      $('tk-bridge-status').textContent = error.message;
      return;
    }
    failTkPreview(preview, error.message || t('the_panel_is_closed_exit_and_open_it_again'));
  } finally {
    preview.busy = false;
  }
}
async function openTkPreview(panel) {
  if (state.tkBridge) return;
  const preview = { panel, id: '', timer: null, busy: false, detail: false, revision: '', regions: new Map(),
    generation: state.tkBridgeSettings.generation };
  state.tkBridge = preview;
  const authGeneration = state.authGeneration;
  $('tk-bridge-title').textContent = tkPanelTitle(panel);
  $('tk-bridge-status').textContent = t('opening_read_only_panel');
  openDialogSmooth($('tk-bridge-dialog'));
  try {
    const result = await tkRequest(preview, 'open');
    preview.id = result.bridge_id;
    if (state.tkBridge !== preview || preview.failed) {
      if (state.authGeneration === authGeneration) await tkRequest(preview, 'close');
      return;
    }
    $('tk-bridge-status').textContent = t('read_only_preview_use_the_desktop_panel_or');
    preview.revision = result.snapshot.revision;
    renderTkSnapshot(preview, result.snapshot);
    preview.timer = setInterval(() => refreshTkPreview(preview), 5000);
  } catch (error) {
    if (state.tkBridge === preview) $('tk-bridge-status').textContent = error.message;
  }
}
function pluginPageRestoreTarget() {
  if (state.page !== 'plugin-page' || !state.frameNamespace || !state.framePath) return null;
  return { namespace: state.frameNamespace, path: state.framePath };
}
function suspendPluginPages() {
  if (!state.pluginReload) {
    state.pluginReload = {
      navigation: state.navigationGeneration,
      active: pluginPageRestoreTarget(),
      hadFrames: state.frames.size > 0,
    };
  }
  state.pluginListGeneration++;
  state.pluginPageGeneration++;
  if (state.frames.size) destroyFrames();
  $('menu-dialog').close();
  state.pluginAccountsDialog.openGeneration++;
  state.accountPluginsDialog.openGeneration++;
  $('plugin-accounts-dialog')?.close();
  $('account-plugins-dialog')?.close();
  if (state.page === 'plugin-page') setPageTitle(t('plugin_pages'));
  state.plugins = {};
  state.pages = [];
  renderPlugins();
  renderPluginNavigation();
}
async function restorePluginsAfterReload(reloaded = true) {
  const sourcePage = state.page;
  const pending = state.pluginReload;
  state.pluginReload = null;
  const navigation = pending?.navigation ?? state.navigationGeneration;
  const active = pending?.active ?? pluginPageRestoreTarget();
  const hadFrames = pending?.hadFrames || state.frames.size > 0;
  if (state.frames.size) destroyFrames();
  await Promise.all([loadPlugins(), loadPluginAccounts(), reloaded ? loadOpkFiles() : null]);
  if (active && navigation === state.navigationGeneration && state.page === 'plugin-page') {
    const page = state.pages.find((entry) => embeddedPluginPage(entry) &&
      entry.namespace === active.namespace && entry.path === active.path);
    if (page) {
      try {
        await openPluginPage(page);
        if (reloaded) {
          notify(t('plugins_reloaded_the_current_plugin_page'), {
            kind: 'success',
            page: sourcePage,
          });
        }
      } catch (error) {
        notifyError(error);
      }
    } else {
      await navigate('plugins');
      if (reloaded) {
        notify(t('plugins_reloaded_the_previous_plugin_page_is_no'), {
          kind: 'warning',
          page: sourcePage,
        });
      }
    }
  } else if (hadFrames && reloaded) {
    notify(t('plugins_reloaded_cached_plugin_pages_were'), { kind: 'success', page: sourcePage });
  }
}
function pluginEffectivePriority(namespace, plugin) {
  const info = state.pluginPriority[namespace] || {};
  return Number.isInteger(info.effective) ? info.effective : plugin[6] || 0;
}
function pluginPriorityText(namespace, plugin) {
  const info = state.pluginPriority[namespace] || {};
  const effective = pluginEffectivePriority(namespace, plugin);
  if (!Number.isInteger(info.user)) return t('default_4', { 0: effective });
  const def = info.default ?? effective;
  return info.user === def ? String(effective) : t('default_3', { 0: effective, 1: def });
}
// 与加载器的 (生效优先级, namespace) 排序保持一致。
function namespaceCompare(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}
function pluginEntries() {
  const rank = new Map(state.pluginOrder.map((namespace, index) => [namespace, index]));
  const fallback = (namespace, plugin) =>
    state.pluginOrder.length + pluginEffectivePriority(namespace, plugin);
  return Object.entries(state.plugins).sort((a, b) => {
    const left = rank.has(a[0]) ? rank.get(a[0]) : fallback(a[0], a[1]);
    const right = rank.has(b[0]) ? rank.get(b[0]) : fallback(b[0], b[1]);
    return left - right || namespaceCompare(a[0], b[0]);
  });
}
function sortedPluginOrder() {
  return Object.keys(state.plugins).sort(
    (a, b) =>
      pluginEffectivePriority(a, state.plugins[a]) - pluginEffectivePriority(b, state.plugins[b]) ||
      namespaceCompare(a, b),
  );
}
async function savePluginPriority(namespace, priority) {
  const sourcePage = state.page;
  if (priority !== null && (!Number.isSafeInteger(priority) || priority < 0))
    throw new Error(t('priority_must_be_a_non_negative_integer'));
  if (!state.priorityRevision) throw new Error(state.priorityError || t('the_plugin_priority_file_is_not_editable'));
  const result = await api('/api/plugins/priority', {
    method: 'PUT',
    body: { revision: state.priorityRevision, plugins: { [namespace]: priority } },
  });
  state.priorityRevision = result.revision || '';
  const info = { ...(state.pluginPriority[namespace] || {}) };
  info.default = info.default ?? state.plugins[namespace]?.[6] ?? 0;
  info.user = priority;
  info.effective = priority === null ? info.default : priority;
  info.source = priority === null ? 'default' : 'user';
  state.pluginPriority[namespace] = info;
  state.pluginOrder = sortedPluginOrder();
  renderPlugins();
  notify(priority === null
    ? t('restored_the_default_priority')
    : t('priority_updated_to_taking_effect_live', { 0: priority }), {
    kind: 'success',
    page: sourcePage,
  });
}
let menuDialogGeneration = 0;

function renderMenuPriorityError() {
  const node = $('menu-priority-error');
  const text = state.menuPriorityError || state.priorityError;
  node.hidden = !text;
  node.textContent = text;
}

function syncMenuPriorityControls(namespace, plugin) {
  const info = state.pluginPriority[namespace] || {};
  const effective = pluginEffectivePriority(namespace, plugin);
  const user = Number.isInteger(info.user) ? info.user : null;
  const def = info.default ?? effective;
  $('menu-priority').textContent = pluginPriorityText(namespace, plugin);
  renderMenuPriorityError();
  $('menu-priority-hint').textContent = user === null
    ? t('default_6', { 0: def })
    : t('custom_default', { 0: def });
  const input = $('menu-priority-input');
  const applyBtn = $('menu-priority-apply');
  const resetBtn = $('menu-priority-reset');
  const current = () => {
    if (input.value === '') return null;
    const value = Number(input.value);
    return Number.isSafeInteger(value) && value >= 0 ? value : null;
  };
  if (!state.menuPriorityDirty && document.activeElement !== input) input.value = String(effective);
  const updateControls = () => {
    const value = current();
    input.disabled = state.menuPrioritySaving || Boolean(state.priorityError);
    applyBtn.disabled = input.disabled || value === null || value === effective;
    resetBtn.disabled = input.disabled || user === null;
  };
  const runPrioritySave = async (value) => {
    if (state.menuPrioritySaving) return;
    const auth = state.authGeneration;
    const generation = menuDialogGeneration;
    const currentDialog = () => $('menu-dialog').open && state.menuNamespace === namespace &&
      generation === menuDialogGeneration;
    state.menuPrioritySaving = true;
    state.menuPriorityError = '';
    renderMenuPriorityError();
    updateControls();
    try {
      await savePluginPriority(namespace, value);
      if (currentDialog()) {
        state.menuPriorityDirty = false;
        input.value = String(pluginEffectivePriority(namespace, plugin));
      }
    } catch (error) {
      if (currentDialog() && !error.authHandled && !error.authObsolete) state.menuPriorityError = error.message;
      notifyError(error);
    } finally {
      if (auth === state.authGeneration) {
        state.menuPrioritySaving = false;
        refreshOpenMenuPriority();
      }
    }
  };
  applyBtn.onclick = () => runPrioritySave(current());
  resetBtn.onclick = () => runPrioritySave(null);
  input.oninput = () => {
    state.menuPriorityDirty = true;
    state.menuPriorityError = '';
    renderMenuPriorityError();
    updateControls();
  };
  input.onkeydown = (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      applyBtn.click();
    }
  };
  updateControls();
}

function renderMenuFusion(namespace) {
  const section = $('menu-fusion-section');
  const actions = $('menu-fusion-actions');
  if (!section || !actions) return;
  actions.replaceChildren();
  const pages = state.pages.filter((page) => (
    page.namespace === namespace &&
    (embeddedPluginPage(page) || (page.type === 'link' && safeURL(page.url)))
  ));
  for (const page of pages) {
    if (page.type === 'iframe') {
      actions.append(rawButton(page.title || t('frontend_page'), async () => {
        $('menu-dialog').close();
        await openPluginPage(page);
      }));
    } else {
      const link = rawElement('a', page.title || t('frontend_page'), {
        href: page.url,
        target: '_blank',
        rel: 'noopener noreferrer',
        class: 'button-link',
      });
      link.addEventListener('click', () => $('menu-dialog').close());
      actions.append(link);
    }
  }
  const tkPanels = (state.tkBridgeSettings?.panels || []).filter(
    (panel) => panel.namespace === namespace && panel.available,
  );
  for (const panel of tkPanels) {
    const canLaunch = tkPanelCanLaunch(panel);
    const label = t('text_2', { 0: panel.title, 1: tkPanelAction(panel) });
    actions.append(rawButton(label, () => {
      $('menu-dialog').close();
      if (canLaunch) return openTkPreview(panel);
      focusTkPanelControl(panel);
    }));
  }
  section.hidden = actions.childElementCount === 0;
}

// 优先级可能被其它会话改动，弹窗只会在打开时写一次文案；列表重渲染时同步刷新，
// 避免已打开的菜单一直显示过期的生效优先级。
function refreshOpenMenuPriority() {
  if (!$('menu-dialog').open) {
    state.menuNamespace = '';
    return;
  }
  const namespace = state.menuNamespace;
  if (!namespace) return;
  const plugin = state.plugins[namespace];
  if (!plugin) {
    // 插件被卸载后弹窗内容已无意义，直接关掉。
    state.menuNamespace = '';
    $('menu-dialog').close();
    return;
  }
  syncMenuPriorityControls(namespace, plugin);
  renderMenuAccountsSummary(namespace);
  renderMenuFusion(namespace);
}

function resetPluginAccountsState() {
  state.pluginAccountsGeneration++;
  state.pluginAccounts = {};
  state.pluginAccountsList = [];
  state.pluginAccountsRevision = '';
  state.pluginAccountsError = '';
  const pluginDlg = state.pluginAccountsDialog;
  pluginDlg.openGeneration++;
  pluginDlg.namespace = '';
  pluginDlg.initialDisabled = new Set();
  pluginDlg.draftDisabled = new Set();
  pluginDlg.showAll = false;
  pluginDlg.search = '';
  pluginDlg.saving = false;
  pluginDlg.error = '';
  pluginDlg.conflict = false;
  const accountDlg = state.accountPluginsDialog;
  accountDlg.openGeneration++;
  accountDlg.selectedHash = '';
  accountDlg.draftByPlugin = new Map();
  accountDlg.initialByPlugin = new Map();
  accountDlg.showAll = false;
  accountDlg.search = '';
  accountDlg.saving = false;
  accountDlg.error = '';
  accountDlg.conflict = false;
}

function pluginDisabledAccountList(namespace) {
  const raw = state.pluginAccounts?.[namespace]?.disabled_accounts;
  return Array.isArray(raw) ? raw.filter((item) => typeof item === 'string' && item) : [];
}

function pluginAccountsLoaded() {
  return Boolean(state.pluginAccountsList.length || state.pluginAccountsRevision || state.pluginAccountsError);
}

function activePluginAccountHashSet() {
  return new Set(state.pluginAccountsList.map((account) => account.hash));
}

function pluginActiveDisabledAccountCount(namespace) {
  const disabled = pluginDisabledAccountList(namespace);
  if (!disabled.length) return 0;
  // 首次尚未拉取账号列表前先回退原计数；拉取后仅统计现存账号，避免已删除残留 hash 让角标虚高。
  if (!pluginAccountsLoaded()) return disabled.length;
  const existing = activePluginAccountHashSet();
  let count = 0;
  for (const hash of disabled) {
    if (existing.has(hash)) count++;
  }
  return count;
}

function pluginOrphanDisabledAccountCount(disabledSet) {
  if (!disabledSet.size || !pluginAccountsLoaded()) return 0;
  const existing = activePluginAccountHashSet();
  let count = 0;
  for (const hash of disabledSet) {
    if (!existing.has(hash)) count++;
  }
  return count;
}

function pluginAccountDisplayName(account) {
  return account.nickname || account.id || account.hash;
}

function pluginAccountMetaText(account) {
  const parts = [account.platform, account.sdk, account.model].filter(Boolean);
  if (account.nickname) parts.push(String(account.id));
  return parts.join(' / ');
}

function sameStringSet(left, right) {
  if (left.size !== right.size) return false;
  for (const item of left) {
    if (!right.has(item)) return false;
  }
  return true;
}

function renderMenuAccountsSummary(namespace) {
  const summary = $('menu-accounts-summary');
  if (!summary) return;
  const disabledCount = pluginActiveDisabledAccountCount(namespace);
  summary.textContent = disabledCount > 0
    ? t('accounts_disabled', { 0: disabledCount })
    : t('enabled_for_all_accounts');
}

function beginPendingPluginReload(page = state.page) {
  const pending = {
    startedAt: null,
    result: null,
    timer: null,
    page,
    instanceId: state.instance?.instance_id,
    cancelled: false,
    authGeneration: state.authGeneration,
  };
  state.actions.reload = pending;
  syncReloadButtons();
  pending.timer = setTimeout(() => {
    if (state.actions.reload !== pending) return;
    clearAction('reload');
    showActionResult('reload', t('timed_out_waiting_for_the_operation_check_the'), {
      page: pending.page,
      rejected: true,
    });
  }, 90000);
  return pending;
}

function completePendingPluginReload(pending, startedAt) {
  if (!pending || state.actions.reload !== pending) return false;
  if (!Number.isFinite(startedAt)) {
    clearAction('reload');
    return false;
  }
  pending.startedAt = startedAt;
  // 若 WS 已在 HTTP 返回前送达匹配的完成/拒绝事件，直接收尾，避免重载结束后再清空插件页。
  if (pending.result && pending.result.started_at >= pending.startedAt) {
    finishAction('reload', pending.result);
    return false;
  }
  suspendPluginPages();
  if (pending.result) finishAction('reload', pending.result);
  return state.actions.reload === pending;
}

function visiblePluginAccounts(showAll) {
  return showAll
    ? state.pluginAccountsList
    : state.pluginAccountsList.filter((account) => account.enable);
}

function filteredPluginAccounts(showAll, search) {
  const visible = visiblePluginAccounts(showAll);
  const terms = (search || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return visible;
  return visible.filter((account) => {
    const haystack = [
      account.nickname || '',
      account.id || '',
      account.platform || '',
      account.sdk || '',
      account.model || '',
    ].join(' ').toLowerCase();
    return terms.every((term) => haystack.includes(term));
  });
}

function syncPluginAccountsDialogMeta(filtered = filteredPluginAccounts(
  state.pluginAccountsDialog.showAll,
  state.pluginAccountsDialog.search,
)) {
  const dlg = state.pluginAccountsDialog;
  const namespace = dlg.namespace;
  const plugin = state.plugins[namespace];
  const pluginName = plugin?.[0] || namespace;
  $('plugin-accounts-title').textContent = t('plugin_switches');
  $('plugin-accounts-namespace').textContent = `${pluginName}(${namespace})`;

  const showAllBtn = $('plugin-accounts-show-all');
  showAllBtn.setAttribute('aria-pressed', String(dlg.showAll));
  showAllBtn.textContent = t(dlg.showAll ? 'enabled_only' : 'show_all_accounts');

  const errorText = dlg.error || state.pluginAccountsError;
  const errorBar = $('plugin-accounts-error-bar');
  errorBar.hidden = !errorText;
  $('plugin-accounts-dialog-error').textContent = errorText;
  $('plugin-accounts-refresh').hidden = !(dlg.conflict || Boolean(state.pluginAccountsError));

  const visible = visiblePluginAccounts(dlg.showAll);
  const hiddenDisabledCount = state.pluginAccountsList.filter((item) => !item.enable).length;
  const enabledVisibleCount = visible.filter((item) => !dlg.draftDisabled.has(item.hash)).length;
  const orphanCount = pluginOrphanDisabledAccountCount(dlg.draftDisabled);
  let summaryText = '';
  if (!dlg.showAll && hiddenDisabledCount > 0 && orphanCount > 0) {
    summaryText = t('enabled_on_accounts_disabled_accounts_hidden_2', {
      0: enabledVisibleCount,
      1: visible.length,
      2: hiddenDisabledCount,
      3: orphanCount,
    });
  } else if (!dlg.showAll && hiddenDisabledCount > 0) {
    summaryText = t('enabled_on_accounts_disabled_accounts_hidden', {
      0: enabledVisibleCount,
      1: visible.length,
      2: hiddenDisabledCount,
    });
  } else if (orphanCount > 0) {
    summaryText = t('enabled_on_accounts_removed_account_entries_kept', {
      0: enabledVisibleCount,
      1: visible.length,
      2: orphanCount,
    });
  } else {
    summaryText = t('enabled_on_accounts', { 0: enabledVisibleCount, 1: visible.length });
  }
  $('plugin-accounts-summary').textContent = summaryText;

  const controlsDisabled = dlg.saving || Boolean(state.pluginAccountsError);
  $('plugin-accounts-select-all').disabled = dlg.saving || !filtered.length;
  $('plugin-accounts-select-none').disabled = dlg.saving || !filtered.length;
  $('plugin-accounts-reload').disabled = dlg.saving;
  const saveBtn = $('plugin-accounts-save');
  saveBtn.disabled = controlsDisabled;
  saveBtn.textContent = t(dlg.saving ? 'saving' : 'save');
}

function renderPluginAccountsDialog() {
  const dlg = state.pluginAccountsDialog;
  const visible = visiblePluginAccounts(dlg.showAll);
  const filtered = filteredPluginAccounts(dlg.showAll, dlg.search);
  const list = $('plugin-accounts-list');
  const previousScrollTop = list.scrollTop;
  const activeElement = document.activeElement;
  const focusedHash = list.contains(activeElement)
    ? activeElement.closest('[data-account-hash]')?.dataset.accountHash || ''
    : '';
  list.replaceChildren();
  if (!filtered.length) {
    let emptyText = 'no_accounts_available';
    if (state.pluginAccountsList.length && !visible.length && !dlg.showAll) {
      emptyText = 'no_enabled_accounts_click_show_all_accounts_to';
    } else if (visible.length && dlg.search.trim()) {
      emptyText = 'no_matching_accounts';
    }
    list.append(element('div', emptyText, { class: 'plugin-accounts-empty' }));
  } else {
    let restoreTarget = null;
    for (const account of filtered) {
      const row = element('label', null, {
        class: `plugin-accounts-row${account.enable ? '' : ' is-disabled'}`,
        role: 'listitem',
      });
      row.dataset.accountHash = account.hash;
      const checkbox = element('input', null, { type: 'checkbox' });
      checkbox.checked = !dlg.draftDisabled.has(account.hash);
      checkbox.disabled = dlg.saving;
      checkbox.addEventListener('change', () => {
        if (checkbox.checked) dlg.draftDisabled.delete(account.hash);
        else dlg.draftDisabled.add(account.hash);
        dlg.error = '';
        dlg.conflict = false;
        syncPluginAccountsDialogMeta();
      });
      const main = element('span', null, { class: 'plugin-accounts-row-main' });
      const titleLine = element('span', null, { class: 'plugin-accounts-row-title' });
      titleLine.append(rawElement('span', pluginAccountDisplayName(account), {
        class: 'plugin-accounts-row-name',
      }));
      if (!account.enable) {
        titleLine.append(element('span', 'disabled', {
          class: 'account-inline-tag plugin-account-disabled-tag',
        }));
      }
      main.append(titleLine, rawElement('span', pluginAccountMetaText(account), {
        class: 'plugin-accounts-row-meta mono',
      }));
      row.append(checkbox, main);
      list.append(row);
      if (focusedHash && account.hash === focusedHash) restoreTarget = checkbox;
    }
    list.scrollTop = previousScrollTop;
    if (restoreTarget) restoreTarget.focus({ preventScroll: true });
  }
  syncPluginAccountsDialogMeta(filtered);
}

async function openPluginAccountsDialog(namespace) {
  if (!namespace || !state.plugins[namespace]) return;
  const dlg = state.pluginAccountsDialog;
  const openGeneration = ++dlg.openGeneration;
  state.accountPluginsDialog.openGeneration++;
  const authGeneration = state.authGeneration;
  const pluginListGeneration = state.pluginListGeneration;
  await loadPluginAccounts();
  if (
    openGeneration !== dlg.openGeneration ||
    authGeneration !== state.authGeneration ||
    pluginListGeneration !== state.pluginListGeneration ||
    !state.token ||
    !state.plugins[namespace]
  ) {
    return;
  }
  const initial = pluginDisabledAccountList(namespace);
  dlg.namespace = namespace;
  dlg.showAll = false;
  dlg.search = '';
  dlg.saving = false;
  dlg.error = '';
  dlg.conflict = false;
  dlg.initialDisabled = new Set(initial);
  dlg.draftDisabled = new Set(initial);
  $('plugin-accounts-search').value = '';
  $('plugin-accounts-reload').checked = false;
  renderPluginAccountsDialog();
  const dialog = $('plugin-accounts-dialog');
  openDialogSmooth(dialog);
}

async function savePluginAccountsDialog() {
  const dlg = state.pluginAccountsDialog;
  if (dlg.saving || !dlg.namespace) return;
  if (!state.pluginAccountsRevision) {
    dlg.error = state.pluginAccountsError || t('the_plugin_switches_file_is_not_editable');
    syncPluginAccountsDialogMeta();
    return;
  }
  const namespace = dlg.namespace;
  const openGeneration = dlg.openGeneration;
  const reload = Boolean($('plugin-accounts-reload').checked);
  const sourcePage = state.page;
  const unchanged = sameStringSet(dlg.draftDisabled, dlg.initialDisabled);
  if (unchanged) {
    if (!reload) {
      $('plugin-accounts-dialog').close();
      notify(t('no_changes_to_save'), { page: sourcePage });
      return;
    }
    if (state.actions.reload) {
      dlg.error = t('plugins_are_currently_reloading_try_again_later');
      syncPluginAccountsDialogMeta();
      return;
    }
    $('plugin-accounts-dialog').close();
    runAction('reload', '/api/plugins/reload', t('reloading_plugins'));
    return;
  }
  if (reload && state.actions.reload) {
    dlg.error = t('plugins_are_currently_reloading_try_again_later');
    syncPluginAccountsDialogMeta();
    return;
  }
  const disabledList = [...dlg.draftDisabled];
  const pendingReload = reload ? beginPendingPluginReload(sourcePage) : null;
  dlg.saving = true;
  dlg.error = '';
  dlg.conflict = false;
  renderPluginAccountsDialog();
  try {
    const result = await api('/api/plugins/accounts', {
      method: 'PUT',
      body: {
        revision: state.pluginAccountsRevision,
        plugins: { [namespace]: { disabled_accounts: disabledList } },
        reload,
      },
    });
    state.pluginAccountsRevision = result.revision || '';
    if (disabledList.length) state.pluginAccounts[namespace] = { disabled_accounts: disabledList };
    else delete state.pluginAccounts[namespace];
    state.pluginAccountsError = '';
    if (openGeneration === dlg.openGeneration) {
      dlg.initialDisabled = new Set(disabledList);
      $('plugin-accounts-dialog').close();
    }
    renderPlugins();
    if (reload) {
      const hadEarlyMatch = Boolean(
        pendingReload &&
        state.actions.reload === pendingReload &&
        Number.isFinite(result.started_at) &&
        pendingReload.result &&
        pendingReload.result.started_at >= result.started_at,
      );
      if (hadEarlyMatch) {
        notify(t('saved_plugin_switch_settings'), { kind: 'success', page: sourcePage });
        completePendingPluginReload(pendingReload, result.started_at);
      } else {
        const waiting = completePendingPluginReload(pendingReload, result.started_at);
        notify(
          t(waiting ? 'saved_plugin_switch_settings_reloading_plugins' : 'saved_plugin_switch_settings'),
          { kind: 'success', page: sourcePage },
        );
      }
    } else {
      notify(t('saved_plugin_switch_settings_active_immediately'), { kind: 'success', page: sourcePage });
    }
  } catch (error) {
    if (pendingReload && state.actions.reload === pendingReload) {
      clearAction('reload');
    }
    if (!error.authHandled && !error.authObsolete) {
      if (error.data?.saved && error.data?.revision) {
        state.pluginAccountsRevision = error.data.revision;
        if (disabledList.length) state.pluginAccounts[namespace] = { disabled_accounts: disabledList };
        else delete state.pluginAccounts[namespace];
        if (openGeneration === dlg.openGeneration) dlg.initialDisabled = new Set(disabledList);
        state.pluginAccountsError = '';
        renderPlugins();
      }
      if (openGeneration === dlg.openGeneration) {
        dlg.error = error.message || String(error);
        dlg.conflict = error.status === 409;
      }
      notifyError(error);
    }
  } finally {
    if (openGeneration === dlg.openGeneration) {
      dlg.saving = false;
      if ($('plugin-accounts-dialog').open) renderPluginAccountsDialog();
    }
  }
}

function initAccountPluginsDraft() {
  const dlg = state.accountPluginsDialog;
  const namespaces = new Set([
    ...Object.keys(state.plugins),
    ...Object.keys(state.pluginAccounts),
  ]);
  dlg.initialByPlugin = new Map();
  dlg.draftByPlugin = new Map();
  for (const namespace of namespaces) {
    const items = pluginDisabledAccountList(namespace);
    dlg.initialByPlugin.set(namespace, new Set(items));
    dlg.draftByPlugin.set(namespace, new Set(items));
  }
}

function accountDisabledPluginCount(dlg, accountHash) {
  let count = 0;
  for (const namespace of Object.keys(state.plugins)) {
    if (dlg.draftByPlugin.get(namespace)?.has(accountHash)) count++;
  }
  return count;
}

function filteredPluginsForAccount(search) {
  const entries = pluginEntries();
  const terms = (search || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return entries;
  return entries.filter(([namespace, plugin]) => {
    const haystack = [plugin[0], namespace, plugin[2], plugin[4]].join(' ').toLowerCase();
    return terms.every((term) => haystack.includes(term));
  });
}

function syncAccountPluginsAccountBadge(item, disabledCount) {
  const head = item.querySelector('.account-plugins-account-head');
  if (!head) return;
  let badge = head.querySelector('.plugin-accounts-count');
  if (disabledCount > 0) {
    const label = t('plugins_disabled', { 0: disabledCount });
    if (!badge) {
      badge = rawElement('span', label, { class: 'plugin-accounts-count mono' });
      head.append(badge);
    } else {
      badge.textContent = label;
    }
  } else if (badge) {
    badge.remove();
  }
}

function syncAccountPluginsDialogMeta(selectedAccount = null, filteredPlugins = null) {
  const dlg = state.accountPluginsDialog;
  const showAllBtn = $('account-plugins-show-all');
  showAllBtn.setAttribute('aria-pressed', String(dlg.showAll));
  showAllBtn.textContent = t(dlg.showAll ? 'enabled_only' : 'show_all_accounts');

  const errorText = dlg.error || state.pluginAccountsError;
  const errorBar = $('account-plugins-error-bar');
  errorBar.hidden = !errorText;
  $('account-plugins-dialog-error').textContent = errorText;
  $('account-plugins-refresh').hidden = !(dlg.conflict || Boolean(state.pluginAccountsError));

  const visibleAccounts = visiblePluginAccounts(dlg.showAll);
  const currentAccount = selectedAccount || visibleAccounts.find((account) => account.hash === dlg.selectedHash) || null;
  const allPlugins = pluginEntries();
  const visiblePlugins = filteredPlugins || filteredPluginsForAccount(dlg.search);

  for (const item of $('account-plugins-account-list').querySelectorAll('.account-plugins-account-item')) {
    const hash = item.dataset.accountHash || '';
    item.setAttribute('aria-selected', String(hash === dlg.selectedHash));
    syncAccountPluginsAccountBadge(item, accountDisabledPluginCount(dlg, hash));
  }

  if (!currentAccount) {
    $('account-plugins-selected-name').textContent = t('none_selected');
    $('account-plugins-selected-meta').textContent = '';
    $('account-plugins-summary').textContent = '';
  } else {
    $('account-plugins-selected-name').textContent = pluginAccountDisplayName(currentAccount);
    $('account-plugins-selected-meta').textContent = pluginAccountMetaText(currentAccount);
    const enabledCount = allPlugins.filter(
      ([namespace]) => !dlg.draftByPlugin.get(namespace)?.has(currentAccount.hash),
    ).length;
    $('account-plugins-summary').textContent = t('enabled_plugins', {
      0: enabledCount,
      1: allPlugins.length,
    });
  }

  const canToggle = !dlg.saving && Boolean(currentAccount) && visiblePlugins.length > 0;
  $('account-plugins-select-all').disabled = !canToggle;
  $('account-plugins-select-none').disabled = !canToggle;
  $('account-plugins-reload').disabled = dlg.saving;
  const saveBtn = $('account-plugins-save');
  saveBtn.disabled = dlg.saving || Boolean(state.pluginAccountsError);
  saveBtn.textContent = t(dlg.saving ? 'saving' : 'save');
}

function renderAccountPluginsList(selectedAccount) {
  const dlg = state.accountPluginsDialog;
  const allPlugins = pluginEntries();
  const filteredPlugins = filteredPluginsForAccount(dlg.search);
  const pluginList = $('account-plugins-list');
  const previousScrollTop = pluginList.scrollTop;
  const activeElement = document.activeElement;
  const focusedNamespace = pluginList.contains(activeElement)
    ? activeElement.closest('[data-plugin-namespace]')?.dataset.pluginNamespace || ''
    : '';
  pluginList.replaceChildren();

  if (!selectedAccount) {
    pluginList.append(element('div', 'select_an_account_first', { class: 'plugin-accounts-empty' }));
    return filteredPlugins;
  }
  if (!filteredPlugins.length) {
    const emptyText = allPlugins.length && dlg.search.trim()
      ? 'no_matching_plugins'
      : 'no_plugins_are_loaded';
    pluginList.append(element('div', emptyText, { class: 'plugin-accounts-empty' }));
    return filteredPlugins;
  }
  let restoreTarget = null;
  for (const [namespace, plugin] of filteredPlugins) {
    const disabledSet = dlg.draftByPlugin.get(namespace);
    const row = element('label', null, { class: 'plugin-accounts-row', role: 'listitem' });
    row.dataset.pluginNamespace = namespace;
    const checkbox = element('input', null, { type: 'checkbox' });
    checkbox.checked = !disabledSet?.has(selectedAccount.hash);
    checkbox.disabled = dlg.saving;
    checkbox.addEventListener('change', () => {
      let target = dlg.draftByPlugin.get(namespace);
      if (!target) {
        target = new Set();
        dlg.draftByPlugin.set(namespace, target);
      }
      if (checkbox.checked) target.delete(selectedAccount.hash);
      else target.add(selectedAccount.hash);
      dlg.error = '';
      dlg.conflict = false;
      syncAccountPluginsDialogMeta(selectedAccount, filteredPlugins);
    });
    const main = element('span', null, { class: 'plugin-accounts-row-main' });
    const titleLine = element('span', null, { class: 'plugin-accounts-row-title' });
    titleLine.append(rawElement('span', plugin[0] || namespace, {
      class: 'plugin-accounts-row-name',
    }));
    if (plugin[1]) {
      titleLine.append(rawElement('span', plugin[1], { class: 'plugin-version' }));
    }
    main.append(titleLine, rawElement('span', namespace, {
      class: 'plugin-accounts-row-meta mono',
    }));
    row.append(checkbox, main);
    pluginList.append(row);
    if (focusedNamespace && namespace === focusedNamespace) restoreTarget = checkbox;
  }
  pluginList.scrollTop = previousScrollTop;
  if (restoreTarget) restoreTarget.focus({ preventScroll: true });
  return filteredPlugins;
}

function renderAccountPluginsDialog() {
  const dlg = state.accountPluginsDialog;
  const visibleAccounts = visiblePluginAccounts(dlg.showAll);
  if (!visibleAccounts.some((account) => account.hash === dlg.selectedHash)) {
    dlg.selectedHash = visibleAccounts[0]?.hash || '';
  }

  const accountList = $('account-plugins-account-list');
  const previousAccountScrollTop = accountList.scrollTop;
  const activeElement = document.activeElement;
  const focusedAccountHash = accountList.contains(activeElement)
    ? activeElement.closest('[data-account-hash]')?.dataset.accountHash || ''
    : '';
  accountList.replaceChildren();
  if (!visibleAccounts.length) {
    const emptyText = state.pluginAccountsList.length && !dlg.showAll
      ? 'no_enabled_accounts_click_show_all_accounts_to'
      : 'no_accounts_available';
    accountList.append(element('div', emptyText, { class: 'plugin-accounts-empty' }));
  } else {
    let restoreAccountTarget = null;
    for (const account of visibleAccounts) {
      const selected = account.hash === dlg.selectedHash;
      const disabledCount = accountDisabledPluginCount(dlg, account.hash);
      const item = element('button', null, {
        type: 'button',
        role: 'option',
        class: `account-plugins-account-item${account.enable ? '' : ' is-disabled'}`,
        'aria-selected': String(selected),
      });
      item.dataset.accountHash = account.hash;
      const head = element('span', null, { class: 'account-plugins-account-head' });
      const titleLine = element('span', null, { class: 'plugin-accounts-row-title' });
      titleLine.append(rawElement('span', pluginAccountDisplayName(account), {
        class: 'plugin-accounts-row-name',
      }));
      if (!account.enable) {
        titleLine.append(element('span', 'disabled', {
          class: 'account-inline-tag plugin-account-disabled-tag',
        }));
      }
      head.append(titleLine);
      if (disabledCount > 0) {
        head.append(rawElement('span', t('plugins_disabled', { 0: disabledCount }), {
          class: 'plugin-accounts-count mono',
        }));
      }
      item.append(head, rawElement('span', pluginAccountMetaText(account), {
        class: 'plugin-accounts-row-meta mono',
      }));
      item.addEventListener('click', () => {
        if (dlg.selectedHash === account.hash) return;
        dlg.selectedHash = account.hash;
        const filteredPlugins = renderAccountPluginsList(account);
        syncAccountPluginsDialogMeta(account, filteredPlugins);
      });
      accountList.append(item);
      if (focusedAccountHash && account.hash === focusedAccountHash) restoreAccountTarget = item;
    }
    accountList.scrollTop = previousAccountScrollTop;
    if (restoreAccountTarget) restoreAccountTarget.focus({ preventScroll: true });
  }

  const selectedAccount = visibleAccounts.find((account) => account.hash === dlg.selectedHash) || null;
  const filteredPlugins = renderAccountPluginsList(selectedAccount);
  syncAccountPluginsDialogMeta(selectedAccount, filteredPlugins);
}

async function openAccountPluginsDialog() {
  const dlg = state.accountPluginsDialog;
  const openGeneration = ++dlg.openGeneration;
  state.pluginAccountsDialog.openGeneration++;
  const authGeneration = state.authGeneration;
  const pluginListGeneration = state.pluginListGeneration;
  await loadPluginAccounts();
  if (
    openGeneration !== dlg.openGeneration ||
    authGeneration !== state.authGeneration ||
    pluginListGeneration !== state.pluginListGeneration ||
    !state.token
  ) {
    return;
  }
  dlg.showAll = false;
  dlg.search = '';
  dlg.saving = false;
  dlg.error = '';
  dlg.conflict = false;
  $('account-plugins-search').value = '';
  $('account-plugins-reload').checked = false;
  initAccountPluginsDraft();
  const visible = visiblePluginAccounts(dlg.showAll);
  dlg.selectedHash = visible[0]?.hash || '';
  renderAccountPluginsDialog();
  const dialog = $('account-plugins-dialog');
  openDialogSmooth(dialog);
}

async function saveAccountPluginsDialog() {
  const dlg = state.accountPluginsDialog;
  if (dlg.saving) return;
  if (!state.pluginAccountsRevision) {
    dlg.error = state.pluginAccountsError || t('the_plugin_switches_file_is_not_editable');
    syncAccountPluginsDialogMeta();
    return;
  }
  const changes = {};
  for (const [namespace, draftSet] of dlg.draftByPlugin.entries()) {
    const initialSet = dlg.initialByPlugin.get(namespace) || new Set();
    if (!sameStringSet(draftSet, initialSet)) {
      changes[namespace] = { disabled_accounts: [...draftSet] };
    }
  }
  const openGeneration = dlg.openGeneration;
  const reload = Boolean($('account-plugins-reload').checked);
  const sourcePage = state.page;
  if (!Object.keys(changes).length) {
    if (!reload) {
      $('account-plugins-dialog').close();
      notify(t('no_changes_to_save'), { page: sourcePage });
      return;
    }
    if (state.actions.reload) {
      dlg.error = t('plugins_are_currently_reloading_try_again_later');
      syncAccountPluginsDialogMeta();
      return;
    }
    $('account-plugins-dialog').close();
    runAction('reload', '/api/plugins/reload', t('reloading_plugins'));
    return;
  }
  if (reload && state.actions.reload) {
    dlg.error = t('plugins_are_currently_reloading_try_again_later');
    syncAccountPluginsDialogMeta();
    return;
  }
  const pendingReload = reload ? beginPendingPluginReload(sourcePage) : null;
  dlg.saving = true;
  dlg.error = '';
  dlg.conflict = false;
  renderAccountPluginsDialog();
  try {
    const result = await api('/api/plugins/accounts', {
      method: 'PUT',
      body: {
        revision: state.pluginAccountsRevision,
        plugins: changes,
        reload,
      },
    });
    state.pluginAccountsRevision = result.revision || '';
    for (const [namespace, entry] of Object.entries(changes)) {
      if (entry.disabled_accounts.length) {
        state.pluginAccounts[namespace] = { disabled_accounts: entry.disabled_accounts };
      } else {
        delete state.pluginAccounts[namespace];
      }
      if (openGeneration === dlg.openGeneration) {
        dlg.initialByPlugin.set(namespace, new Set(entry.disabled_accounts));
      }
    }
    state.pluginAccountsError = '';
    if (openGeneration === dlg.openGeneration) $('account-plugins-dialog').close();
    renderPlugins();
    if (reload) {
      const hadEarlyMatch = Boolean(
        pendingReload &&
        state.actions.reload === pendingReload &&
        Number.isFinite(result.started_at) &&
        pendingReload.result &&
        pendingReload.result.started_at >= result.started_at,
      );
      if (hadEarlyMatch) {
        notify(t('saved_plugin_switch_settings'), { kind: 'success', page: sourcePage });
        completePendingPluginReload(pendingReload, result.started_at);
      } else {
        const waiting = completePendingPluginReload(pendingReload, result.started_at);
        notify(
          t(waiting ? 'saved_plugin_switch_settings_reloading_plugins' : 'saved_plugin_switch_settings'),
          { kind: 'success', page: sourcePage },
        );
      }
    } else {
      notify(t('saved_plugin_switch_settings_active_immediately'), { kind: 'success', page: sourcePage });
    }
  } catch (error) {
    if (pendingReload && state.actions.reload === pendingReload) {
      clearAction('reload');
    }
    if (!error.authHandled && !error.authObsolete) {
      if (error.data?.saved && error.data?.revision) {
        state.pluginAccountsRevision = error.data.revision;
        for (const [namespace, entry] of Object.entries(changes)) {
          if (entry.disabled_accounts.length) {
            state.pluginAccounts[namespace] = { disabled_accounts: entry.disabled_accounts };
          } else {
            delete state.pluginAccounts[namespace];
          }
          if (openGeneration === dlg.openGeneration) {
            dlg.initialByPlugin.set(namespace, new Set(entry.disabled_accounts));
          }
        }
        state.pluginAccountsError = '';
        renderPlugins();
      }
      if (openGeneration === dlg.openGeneration) {
        dlg.error = error.message || String(error);
        dlg.conflict = error.status === 409;
      }
      notifyError(error);
    }
  } finally {
    if (openGeneration === dlg.openGeneration) {
      dlg.saving = false;
      if ($('account-plugins-dialog').open) renderAccountPluginsDialog();
    }
  }
}

function renderPlugins() {
  const head = $('plugin-head');
  if (head) head.replaceChildren();
  const rows = $('plugin-rows');
  rows.replaceChildren();
  $('plugin-priority-error').hidden = !state.priorityError;
  $('plugin-priority-error').textContent = state.priorityError || '';
  if ($('plugin-accounts-error')) {
    $('plugin-accounts-error').hidden = !state.pluginAccountsError;
    $('plugin-accounts-error').textContent = state.pluginAccountsError || '';
  }
  const allPlugins = pluginEntries();
  const terms = (state.pluginSearch || '').toLowerCase().split(/\s+/).filter(Boolean);
  const plugins = terms.length
    ? allPlugins.filter(([namespace, plugin]) => {
        const haystack = [plugin[0], namespace, plugin[2], plugin[4]].join(' ').toLowerCase();
        return terms.every((term) => haystack.includes(term));
      })
    : allPlugins;
  for (const [namespace, plugin] of plugins) {
    const card = element('article', null, { class: 'plugin-card', role: 'listitem' });
    card.dataset.pluginNamespace = namespace;

    const cardHead = element('div', null, { class: 'plugin-card-head' });
    const identity = element('div', null, { class: 'plugin-card-title-group' });
    const titleRow = element('div', null, { class: 'plugin-card-name-row' });
    titleRow.append(rawElement('span', plugin[0] || namespace, { class: 'plugin-card-name' }));
    if (plugin[1]) titleRow.append(rawElement('span', plugin[1], { class: 'plugin-version' }));
    identity.append(
      titleRow,
      rawElement('div', namespace, { class: 'plugin-card-namespace' }),
    );

    const info = state.pluginPriority[namespace] || {};
    const effective = pluginEffectivePriority(namespace, plugin);
    const user = Number.isInteger(info.user) ? info.user : null;
    const def = info.default ?? effective;
    const isCustom = user !== null && user !== def;
    const prioCell = element('div', null, {
      class: `plugin-prio-cell${isCustom ? ' is-custom' : ''}`,
    });
    prioCell.append(
      element('span', 'priority', { class: 'plugin-prio-label' }),
      rawElement('span', String(effective), { class: 'plugin-prio-num' }),
    );
    if (isCustom) {
      prioCell.append(element('span', t('default_5', { 0: def }), {
        class: 'plugin-prio-default',
      }));
    }
    cardHead.append(identity, prioCell);

    const pluginPages = state.pages.filter((page) => (
      page.namespace === namespace &&
      (embeddedPluginPage(page) || (page.type === 'link' && safeURL(page.url)))
    ));
    const tkPanels = (state.tkBridgeSettings?.panels || []).filter(
      (panel) => panel.namespace === namespace && panel.available,
    );

    const regions = element('div', null, { class: 'card-regions plugin-meta-regions' });
    const statusNodes = [element('span', 'loaded', { class: 'plugin-status-text' })];
    const disabledAccountsCount = pluginActiveDisabledAccountCount(namespace);
    if (disabledAccountsCount > 0) {
      statusNodes.push(rawElement('span', t('accounts_disabled', { 0: disabledAccountsCount }), {
        class: 'account-inline-tag plugin-accounts-badge',
      }));
    }
    if (tkPanels.length) statusNodes.push(element('span', 'tk_compatible', { class: 'account-inline-tag' }));
    if (pluginPages.length) statusNodes.push(element('span', 'frontend_page', { class: 'account-inline-tag' }));
    regions.append(
      cardRegion('author', plugin[2] || '—'),
      cardRegion('status', statusNodes),
    );

    card.append(cardHead, regions);
    if (plugin[4]) {
      const desc = rawElement('p', plugin[4], { class: 'plugin-desc', title: plugin[4] });
      desc.addEventListener('click', () => desc.classList.toggle('expanded'));
      card.append(desc);
    }
    if (state.showPath) {
      // plugin[5] 是插件所在的上级目录，Windows 分隔符统一成正斜杠再拼相对路径。
      const prefix = plugin[5] ? `${plugin[5].replaceAll('\\', '/')}/` : '';
      card.append(rawElement('div', `/${prefix}${namespace}`, { class: 'plugin-path-line mono' }));
    }

    const actions = element('div', null, { class: 'actions plugin-card-actions' });
    if (pluginPages.length) {
      const first = pluginPages[0];
      const pageBtnLabel = pluginPages.length > 1
        ? `${t('frontend_page')} (${pluginPages.length})`
        : t('frontend_page');
      if (first.type === 'iframe') {
        const pageBtn = rawButton(pageBtnLabel, () => openPluginPage(first), 'primary');
        pageBtn.title = first.title || t('frontend_page');
        actions.append(pageBtn);
      } else {
        actions.append(rawElement('a', pageBtnLabel, {
          href: first.url,
          target: '_blank',
          rel: 'noopener noreferrer',
          class: 'button-link primary',
          title: first.title || t('frontend_page'),
        }));
      }
    }
    if (tkPanels.length) {
      const panel = tkPanels[0];
      const canLaunch = tkPanelCanLaunch(panel);
      actions.append(rawButton(tkPanelAction(panel), () => (
        canLaunch ? openTkPreview(panel) : focusTkPanelControl(panel)
      )));
    }
    actions.append(rawButton(t('plugin_switches'), () => openPluginAccountsDialog(namespace)));
    const menuLabel = plugin[3]?.length
      ? t('menu_settings_2', { 0: plugin[3].length })
      : t('menu_settings');
    actions.append(rawButton(menuLabel, () => pluginMenu(namespace)));
    card.append(actions);
    card.ondblclick = (ev) => {
      if (!ev.target.closest('button, a, input')) pluginMenu(namespace);
    };
    rows.append(card);
  }
  if (!plugins.length) {
    const emptyText = allPlugins.length && terms.length
      ? 'no_matching_plugins'
      : 'no_plugins_are_loaded';
    rows.append(element('div', emptyText, { class: 'plugin-empty' }));
  }
  $('toggle-path').textContent = t(state.showPath ? 'hide_path' : 'show_path');
  refreshOpenMenuPriority();
}
function renderTkMenuStatus(namespace) {
  const status = $('menu-tk-status');
  const settings = state.tkBridgeSettings;
  const hasMenu = Boolean(state.plugins[namespace]?.[3]?.length);
  status.hidden = !settings || !hasMenu;
  if (!status.hidden) {
    const match = settings.panels.some((panel) => panel.namespace === namespace);
    status.textContent = settings.error || t(match
      ? 'manage_read_only_previews_in_the_gui_panels'
      : 'this_plugin_version_has_no_reviewed_tk');
  }
  if ($('menu-dialog').open && state.menuNamespace === namespace) {
    renderMenuFusion(namespace);
  }
}

function pluginMenu(namespace) {
  const plugin = state.plugins[namespace];
  if (!plugin) return;
  state.menuNamespace = namespace;
  menuDialogGeneration++;
  state.menuPriorityDirty = false;
  state.menuPriorityError = '';
  $('menu-priority-input').value = String(pluginEffectivePriority(namespace, plugin));
  $('menu-title').textContent = plugin[0];
  // 插件名可能重复，信息区固定按 命名空间 / 版本 / 优先级 / 介绍 展示。
  if ($('menu-version')) $('menu-version').textContent = plugin[1] || '—';
  $('menu-namespace').textContent = namespace;
  $('menu-info').textContent = plugin[4];
  syncMenuPriorityControls(namespace, plugin);
  renderMenuAccountsSummary(namespace);
  if ($('menu-accounts-open')) {
    $('menu-accounts-open').onclick = () => {
      $('menu-dialog').close();
      openPluginAccountsDialog(namespace).catch(notifyError);
    };
  }
  renderMenuFusion(namespace);
  $('menu-items').replaceChildren();
  for (const item of plugin[3] || [])
    $('menu-items').append(
      rawButton(item[0], async () => {
        const sourcePage = state.page;
        await api('/api/plugin_event', { method: 'POST', body: { namespace, event: item[2] } });
        $('menu-dialog').close();
        notify(t('executed', { 0: item[0] }), { kind: 'success', page: sourcePage });
      }),
    );
  if (!plugin[3]?.length) $('menu-items').append(element('p', 'this_plugin_declares_no_menu'));
  renderTkMenuStatus(namespace);
  openDialogSmooth($('menu-dialog'));
}
function pluginPagePath(page) {
  const path = page.path;
  if (typeof path !== 'string' || /[\\:*?"<>|\u0000-\u001f]/.test(path)) return null;
  const invalid = path
    .split('/')
    .some((part) => !part || part.startsWith('.') || /[ .]$/.test(part));
  return invalid ? null : path;
}
function embeddedPluginPage(page) {
  return page.type === 'iframe' && typeof page.path === 'string' && pluginPagePath(page) !== null;
}
function pluginPageLabel(page) {
  const pages = state.pages.filter(
    (item) => embeddedPluginPage(item) || (item.type === 'link' && safeURL(item.url)),
  );
  const name = state.plugins[page.namespace]?.[0] || page.namespace;
  const duplicateName = pages.some(
    (item) =>
      item.namespace !== page.namespace &&
      (state.plugins[item.namespace]?.[0] || item.namespace) === name,
  );
  const siblings = pages.filter((item) => item.namespace === page.namespace);
  let label = duplicateName ? t('text_2', { 0: name, 1: page.namespace }) : name;
  if (siblings.length > 1 || page.title !== name) label += ` / ${page.title}`;
  if (siblings.filter((item) => item.title === page.title).length > 1) {
    label += `（${page.type === 'iframe' ? page.path : page.url}）`;
  }
  return label;
}
function appendPluginPage(container, page) {
  if (page.type === 'link') {
    const entry = rawElement('a', page.title, {
      href: page.url,
      target: '_blank',
      rel: 'noopener noreferrer',
      class: 'plugin-link-external',
    });
    entry.addEventListener('click', () => setPluginPagesOpen(false, { restoreFocus: false }));
    container.append(entry);
    return entry;
  }
  const row = element('div', null, { class: 'plugin-link-row' });
  const entry = rawButton(page.title, () => openPluginPage(page), 'plugin-link-entry');
  entry.dataset.pluginNamespace = page.namespace;
  entry.dataset.pluginPath = page.path;
  // 每个页面单独关闭；只有已保活（还在缓存里）的条目才显示这个 ×。
  const close = button('×', () => closePluginPage(page), 'plugin-link-close');
  const label = pluginPageLabel(page);
  entry.title = page.title;
  entry.setAttribute('aria-label', page.title);
  close.title = t('close_3', { 0: label });
  close.setAttribute('aria-label', t('close_2', { 0: label }));
  row.append(entry, close);
  container.append(row);
  return entry;
}
function hasEmbeddedPluginPage(namespace, path) {
  return Boolean(state.plugins[namespace]) && state.pages.some((item) =>
    embeddedPluginPage(item) && item.namespace === namespace && item.path === path,
  );
}
function renderPluginNavigation() {
  $('plugin-links').replaceChildren();
  const groups = new Map();
  const embeddedKeys = new Set();
  for (const page of state.pages) {
    const embedded = embeddedPluginPage(page);
    if (!embedded && !(page.type === 'link' && safeURL(page.url))) continue;
    if (embedded) embeddedKeys.add(frameKey(page.namespace, page.path));
    if (!groups.has(page.namespace)) groups.set(page.namespace, []);
    groups.get(page.namespace).push(page);
  }
  for (const namespace of state.collapsedPluginGroups) {
    if ((groups.get(namespace)?.length || 0) < 2) state.collapsedPluginGroups.delete(namespace);
  }
  for (const [namespace, pages] of groups) {
    const group = element('div', null, { class: 'plugin-page-group' });
    group.dataset.pluginNamespace = namespace;
    const name = state.plugins[namespace]?.[0] || namespace;
    const label = element('span', null, { class: 'plugin-group-label' });
    const groupName = rawElement('span', name, { class: 'plugin-group-name' });
    groupName.title = name;
    const groupNamespace = rawElement('span', namespace, { class: 'plugin-group-namespace' });
    groupNamespace.title = namespace;
    label.append(groupName, groupNamespace);
    if (pages.length === 1) {
      const page = pages[0];
      const entry = appendPluginPage(group, page);
      entry.classList.add('plugin-single-entry');
      const pageLabel = element('span', null, { class: 'plugin-group-label' });
      const pageName = rawElement('span', page.title, { class: 'plugin-group-name' });
      pageName.title = page.title;
      const pageNamespace = rawElement('span', namespace, { class: 'plugin-group-namespace' });
      pageNamespace.title = namespace;
      pageLabel.append(pageName, pageNamespace);
      entry.replaceChildren(pageLabel);
      entry.title = name;
      entry.setAttribute('aria-label', t('text_2', { 0: page.title, 1: namespace }));
      $('plugin-links').append(group);
      continue;
    }
    const id = `plugin-page-children-${$('plugin-links').children.length}`;
    const toggle = button(null, () => {
      const nextExpanded = toggle.getAttribute('aria-expanded') !== 'true';
      setPluginGroupExpanded(group, nextExpanded, { animate: nextExpanded });
    }, 'plugin-group-toggle');
    toggle.id = `${id}-toggle`;
    toggle.setAttribute('aria-controls', id);
    toggle.append(
      element('span', '▾', { class: 'disclosure-arrow', 'aria-hidden': 'true' }),
      label,
      element('span', String(pages.length), {
        class: 'plugin-group-count',
        'aria-label': t('pages', { 0: pages.length }),
      }),
    );
    const children = element('div', null, {
      id,
      class: 'plugin-group-children',
      role: 'group',
      'aria-labelledby': toggle.id,
    });
    const titles = new Map();
    for (const page of pages) titles.set(page.title, (titles.get(page.title) || 0) + 1);
    for (const page of pages) {
      const entry = appendPluginPage(children, page);
      entry.title = page.title;
      entry.setAttribute('aria-label', t('text_2', { 0: page.title, 1: namespace }));
      if (titles.get(page.title) > 1) {
        const path = page.type === 'iframe' ? page.path : page.url;
        entry.setAttribute('aria-label', t('text_3', {
          0: page.title, 1: namespace, 2: path,
        }));
        entry.append(
          rawElement('span', path, {
            class: 'plugin-entry-path',
          }),
        );
      }
    }
    group.append(toggle, children);
    setPluginGroupExpanded(group, !state.collapsedPluginGroups.has(namespace));
    $('plugin-links').append(group);
  }
  const availablePages = [...groups.values()].reduce((total, pages) => total + pages.length, 0);
  const rail = $('plugin-pages-rail');
  rail.hidden = availablePages === 0;
  if (!availablePages) setPluginPagesOpen(false, { restoreFocus: false });
  if (!$('plugin-links').children.length) $('plugin-links').append(element('p', 'no_plugin_pages'));
  let unloaded = false;
  for (const key of [...state.frames.keys()]) {
    const entry = state.frames.get(key);
    if (state.plugins[entry.namespace] && embeddedKeys.has(key)) continue;
    destroyFrame(key);
    unloaded = true;
  }
  if (unloaded) notify(t('plugin_page_unloaded'), { kind: 'success' });
  syncPluginSelection();
}
function setPluginGroupExpanded(group, expanded, { animate = false } = {}) {
  group.querySelector('.plugin-group-toggle').setAttribute('aria-expanded', String(expanded));
  const children = group.querySelector('.plugin-group-children');
  children.hidden = !expanded;
  if (expanded && animate) restartMotionClass(children, 'is-entering', 200);
  else if (!expanded) children.classList.remove('is-entering');
  if (expanded) state.collapsedPluginGroups.delete(group.dataset.pluginNamespace);
  else state.collapsedPluginGroups.add(group.dataset.pluginNamespace);
}
function syncPluginSelection() {
  $('plugin-links').querySelectorAll('.plugin-link-entry').forEach((entry) => {
    const active =
      entry.dataset.pluginNamespace === state.frameNamespace &&
      entry.dataset.pluginPath === state.framePath;
    const cached = state.frames.has(
      frameKey(entry.dataset.pluginNamespace, entry.dataset.pluginPath),
    );
    entry.classList.toggle('active', active);
    entry.classList.toggle('cached', cached && !active);
    if (active) entry.setAttribute('aria-current', 'page');
    else entry.removeAttribute('aria-current');
    // 单项 × 只在页面还活着时出现；用 visibility 占位，避免出现/消失时行高跳动
    const close = entry.parentElement.querySelector('.plugin-link-close');
    if (close) {
      close.style.visibility = cached ? 'visible' : 'hidden';
      entry.parentElement.classList.toggle('has-close', cached);
    }
  });
  $('plugin-links').querySelectorAll('.plugin-page-group').forEach((group) => {
    const toggle = group.querySelector('.plugin-group-toggle');
    if (!toggle) return;
    toggle.classList.toggle('contains-active', !!group.querySelector('.plugin-link-entry.active'));
    toggle.classList.toggle('contains-cached', !!group.querySelector('.plugin-link-entry.cached'));
  });
  const count = state.frames.size;
  updateAnimatedBadge($('plugin-pages-rail-count'), String(count), count > 0);
  updateAnimatedBadge($('plugin-nav-count'), String(count), count > 0);
  const close = $('plugin-pages-close');
  close.hidden = count === 0;
  $('plugin-navigation-head').classList.toggle('has-close', count > 0);
  close.title = count
    ? t('close_all_plugin_pages_plugins_pages', {
      0: framePluginCount(), 1: count,
    })
    : t('close_all_plugin_pages');
  close.setAttribute('aria-label', close.title);
}
function framePluginCount() {
  return new Set([...state.frames.values()].map((entry) => entry.namespace)).size;
}
function closePluginPage(page) {
  const key = frameKey(page.namespace, page.path);
  if (!state.frames.has(key)) return;
  const wasActive = state.frameNamespace === page.namespace && state.framePath === page.path;
  destroyFrame(key);
  notify(t('closed_plugin_page', { 0: pluginPageLabel(page) }), { kind: 'success' });
  if (wasActive) navigate('plugins').catch(notifyError);
}
function closePluginPages() {
  const count = state.frames.size;
  if (!count) return;
  const pluginCount = framePluginCount();
  destroyFrames();
  notify(t('closed_all_plugin_pages_plugins_pages', {
    0: pluginCount, 1: count,
  }), { kind: 'success' });
  if (state.page === 'plugin-page') navigate('plugins').catch(notifyError);
}
function frameKey(namespace, path) {
  return `${namespace}\n${path}`;
}
function entryOfWindow(source) {
  for (const entry of state.frames.values())
    if (entry.frame.contentWindow === source) return entry;
  return null;
}
function postToFrame(entry, payload) {
  const target = entry && entry.frame.contentWindow;
  if (target) target.postMessage(payload, '*');
}
// 保活的插件页面即使被隐藏也会继续跑定时器与轮询，用可见性通知让插件能自行暂停
function postVisibility(entry, visible) {
  postToFrame(entry, { type: 'olivos:plugin_visibility', visible });
}
function touchFrame(key) {
  const at = state.frameOrder.indexOf(key);
  if (at >= 0) state.frameOrder.splice(at, 1);
  state.frameOrder.push(key);
}
function destroyFrame(key) {
  const entry = state.frames.get(key);
  if (!entry) return;
  entry.frame.remove();
  state.frames.delete(key);
  const at = state.frameOrder.indexOf(key);
  if (at >= 0) state.frameOrder.splice(at, 1);
  for (const [id, owner] of [...state.requests]) if (owner === key) state.requests.delete(id);
  if (state.frame === entry.frame) {
    state.frame = null;
    state.frameNamespace = null;
    state.framePath = null;
  }
  syncPluginSelection();
}
// 超限时销毁最久未使用的页面：hidden 并不会释放内存，只能真销毁
function trimFrames() {
  const limit = Math.max(1, state.frameCacheLimit);
  let dropped = 0;
  while (state.frameOrder.length > limit) {
    const key = state.frameOrder[0];
    const entry = state.frames.get(key);
    if (!entry) {
      state.frameOrder.shift();
      continue;
    }
    if (state.frame === entry.frame) break;
    destroyFrame(key);
    dropped += 1;
  }
  if (dropped) notify(t('plugin_pages_exceeded_the_keep_alive_limit_of', {
    0: limit, 1: dropped,
  }), { kind: 'warning' });
}
function showFrame(entry) {
  for (const item of state.frames.values()) {
    item.frame.hidden = item !== entry;
    postVisibility(item, item === entry);
  }
  state.frame = entry ? entry.frame : null;
  state.frameNamespace = entry ? entry.namespace : null;
  state.framePath = entry ? entry.path : null;
  syncPluginSelection();
}
function dropExternalFrame() {
  if (state.externalFrame) state.externalFrame.remove();
  state.externalFrame = null;
  state.externalPage = null;
}
// 离开插件页签：内嵌页面留驻 DOM 保活，外部临时页面不参与缓存直接销毁
function hideFrames() {
  dropExternalFrame();
  for (const entry of state.frames.values()) {
    entry.frame.hidden = true;
    postVisibility(entry, false);
  }
  state.frame = null;
  state.frameNamespace = null;
  state.framePath = null;
  syncPluginSelection();
}
function destroyFrames() {
  state.pluginPageGeneration++;
  dropExternalFrame();
  for (const entry of state.frames.values()) entry.frame.remove();
  state.frames.clear();
  state.frameOrder.length = 0;
  state.requests.clear();
  state.frame = null;
  state.frameNamespace = null;
  state.framePath = null;
  syncPluginSelection();
}
async function openPluginPage(page) {
  const routePath = pluginPagePath(page);
  if (routePath === null) return;
  const navigation = state.navigationGeneration + 1;
  const pluginPageGeneration = state.pluginPageGeneration;
  await navigate('plugin-page');
  if (navigation !== state.navigationGeneration ||
      pluginPageGeneration !== state.pluginPageGeneration) return;
  dropExternalFrame();
  const key = frameKey(page.namespace, page.path);
  let entry = state.frames.get(key);
  if (!entry) {
    hideFrames();
    // Cookie 可能已过期或被清除，必须先修复再发起 iframe 导航。
    await ensureSession(true);
    if (navigation !== state.navigationGeneration ||
        pluginPageGeneration !== state.pluginPageGeneration ||
        !hasEmbeddedPluginPage(page.namespace, page.path)) return;
    const filename = routePath.split('/').map(encodeURIComponent).join('/');
    const frame = rawElement('iframe', null, {
      title: page.title || t('plugin_pages'),
      src: `/plugin/${encodeURIComponent(page.namespace)}/${filename}`,
      sandbox: pluginSandbox,
    });
    entry = { key, frame, namespace: page.namespace, path: page.path };
    state.frames.set(key, entry);
    $('plugin-frame-container').append(frame);
    // 加载完成时补一次可见性，避免刚就绪的页面不知道自己究竟在前台还是后台
    frame.addEventListener('load', () => postVisibility(entry, state.frame === frame));
  }
  entry.frame.title = page.title;
  touchFrame(key);
  showFrame(entry);
  // 打开页面时把它所属的分组展开，否则侧栏里看不到当前页在哪。
  for (const group of $('plugin-links').querySelectorAll('.plugin-page-group')) {
    if (group.dataset.pluginNamespace !== page.namespace) continue;
    if (group.querySelector('.plugin-group-toggle')) setPluginGroupExpanded(group, true);
  }
  trimFrames();
  setPageTitle(page.title);
  rememberPage();
}
async function openExternalPage(page) {
  await navigate('plugin-page');
  hideFrames();
  const title = page.title || t('plugin_pages');
  state.externalPage = { url: page.url, title };
  state.externalFrame = rawElement('iframe', null, {
    src: page.url,
    title,
    sandbox: externalSandbox,
  });
  $('plugin-frame-container').append(state.externalFrame);
  rememberPage();
  setPageTitle(title);
}
window.addEventListener('message', async (ev) => {
  if (ev.origin !== 'null') return;
  const entry = entryOfWindow(ev.source);
  if (!entry) return;
  const data = ev.data;
  if (data?.type === 'olivos:plugin_auth_required') {
    if (entry.authRetried) {
      notify(t('failed_to_restore_plugin_page_sign_in_close'), { kind: 'error' });
      return;
    }
    entry.authRetried = true;
    try {
      await ensureSession(true);
      if (state.frames.get(entry.key) === entry) entry.frame.src = entry.frame.src;
    } catch (error) {
      notifyError(error);
    }
    return;
  }
  if (
    !data ||
    data.type !== 'olivos:plugin_event' ||
    typeof data.event !== 'string' ||
    typeof data.request_id !== 'string' ||
    data.request_id.length > 128
  )
    return;
  entry.authRetried = false;
  // 同一 request_id 仍在处理中时丢弃重复投递，避免插件页面重发导致事件被执行多次
  if (state.requests.has(data.request_id)) return;
  if (state.requests.size >= 128) {
    notify(t('too_many_pending_plugin_page_replies_refresh'), { kind: 'error' });
    return;
  }
  try {
    state.requests.set(data.request_id, entry.key);
    await ensureSession();
    await api('/api/plugin_event', {
      method: 'POST',
      body: {
        namespace: entry.namespace,
        event: data.event,
        payload: data.payload,
        request_id: data.request_id,
        session: state.session,
      },
    });
  } catch (error) {
    state.requests.delete(data.request_id);
    postToFrame(entry, {
      type: 'olivos:plugin_reply',
      request_id: data.request_id,
      error: error.message,
    });
  }
});
// 同一个操作在插件页和仪表盘各有一个按钮，禁用状态必须同步。
function actionButtons(kind) {
  if (kind === 'restart') return ['dashboard-restart'];
  return ['reload-plugins', 'dashboard-reload-plugins', 'reload-plugin-files', 'plugin-files-reload', 'market-reload-plugins'];
}
const busyInstancePhases = ['pending', 'preparing', 'cancelling', 'saving', 'stopping'];
function isInstanceShuttingDown() {
  const op = state.instance?.operation;
  const lifecycleShuttingDown = Boolean(
    op &&
    ['restart', 'stop', 'exit'].includes(op.operation) &&
    busyInstancePhases.includes(op.phase),
  );
  return Boolean(
    state.actions.restart ||
    state.actions.exit ||
    state.settings?.restarting ||
    lifecycleShuttingDown,
  );
}
// 所有页面的重载插件按钮共用同一状态：重载中转灰并显示「正在重载」，重启或停止中仅锁定点击。
function syncReloadButtons() {
  const reloading = Boolean(state.actions.reload);
  const locked = reloading || isInstanceShuttingDown();
  for (const node of document.querySelectorAll('[data-reload-button]')) {
    node.disabled = locked;
    node.textContent = t(reloading ? 'reloading_plugins' : (node.dataset.reloadLabel || 'reload_plugins'));
    node.setAttribute('aria-busy', String(reloading));
  }
}
function syncExitButton() {
  const exitBtn = $('exit');
  if (!exitBtn) return;
  exitBtn.disabled = isInstanceShuttingDown();
}
function syncRestartButton() {
  const button = $('dashboard-restart');
  const phase = state.instance?.operation?.phase;
  button.disabled = !state.instance?.restart_supported || !state.instance?.ready || isInstanceShuttingDown() ||
    !!state.actions.update?.offer || busyInstancePhases.includes(phase);
  button.title = !state.instance?.restart_supported ? t('start_the_source_instance_with_booter_to_enable')
    : !state.instance?.ready ? t('olivos_is_initializing_try_again_shortly') : '';
  syncSettingsRestartBanner();
  syncExitButton();
  syncReloadButtons();
}
function clearAction(kind) {
  if (kind === 'restart' && state.actions[kind]) state.actions[kind].cancelled = true;
  clearTimeout(state.actions[kind]?.timer);
  state.actions[kind] = null;
  if (kind === 'update') {
    renderUpdateStatus();
    syncRestartButton();
    return;
  }
  if (kind === 'reload') syncReloadButtons();
  else syncRestartButton();
}
function showActionResult(kind, message, { page = state.page, rejected = false } = {}) {
  // 结果用非阻塞提示条呈现，避免重载这类高频操作反复弹出模态窗口。
  notify(t('text_4', { 0: t(kind === 'restart' ? 'restart_olivos' : 'reload_plugins'),
    1: message }), {
    kind: rejected ? 'error' : 'success',
    page,
  });
}
function finishAction(kind, result) {
  const pending = state.actions[kind];
  if (!pending || !Number.isFinite(result.started_at)) return;
  if (kind === 'restart') {
    if (pending.startedAt === null) {
      (pending.earlyResults ||= new Map()).set(result.started_at, result);
      return;
    }
    if (pending.startedAt !== result.started_at) return;
  }
  if (!pending.result || result.started_at >= pending.result.started_at) pending.result = result;
  if (pending.startedAt === null || pending.result.started_at < pending.startedAt) return;
  const { message, rejected } = pending.result;
  if (kind === 'restart' && rejected) pending.cancelled = true;
  const authExpired = kind === 'restart' && pending.authExpired;
  clearAction(kind);
  if (rejected && kind === 'reload' && state.pluginReload) restorePluginsAfterReload(false).catch(notifyError);
  if (authExpired) {
    resetLogin(message, rejected ? 'error' : 'info');
    return;
  }
  showActionResult(kind, message, { page: pending.page, rejected });
}
async function runAction(kind, path, progress) {
  if (state.actions[kind] || ((kind === 'reload' || kind === 'restart') && isInstanceShuttingDown())) return;
  const pending = { startedAt: null, result: null, timer: null, page: state.page,
    instanceId: state.instance?.instance_id, cancelled: false, authExpired: false, authGeneration: state.authGeneration };
  state.actions[kind] = pending;
  if (kind === 'reload') syncReloadButtons();
  else syncRestartButton();
  notify(progress);
  // 重启保存预算由实例配置决定，不能被固定的前端超时截断。
  if (kind !== 'restart') {
    pending.timer = setTimeout(() => {
      if (state.actions[kind] !== pending) return;
      clearAction(kind);
      showActionResult(kind, t('timed_out_waiting_for_the_operation_check_the'), {
        page: pending.page,
        rejected: true,
      });
    }, 90000);
  }
  try {
    const result = await api(path, { method: 'POST' });
    if (state.actions[kind] !== pending) return;
    pending.startedAt = result.started_at;
    if (kind === 'reload') suspendPluginPages();
    if (kind === 'restart') {
      pending.saveTimeout = result.save_timeout * 1000;
      pending.recoveryTimeout = result.recovery_timeout * 1000;
      const resultBeforeResponse = pending.earlyResults?.get(pending.startedAt);
      delete pending.earlyResults;
      const stoppingBeforeResponse = pending.earlyStopping?.has(pending.startedAt);
      delete pending.earlyStopping;
      if (resultBeforeResponse) {
        finishAction('restart', resultBeforeResponse);
      } else {
        watchInstanceRestart(pending).catch(notifyError);
        if (stoppingBeforeResponse || (state.instance?.operation?.operation === 'restart' &&
            state.instance.operation.phase === 'stopping' &&
            state.instance.operation.started_at === pending.startedAt)) {
          waitForRestartAfterLogout(pending);
        }
      }
    }
    if (pending.result) finishAction(kind, pending.result);
  } catch (error) {
    if (state.actions[kind] !== pending) return;
    clearAction(kind);
    if (state.token) showActionResult(kind, error.message || String(error));
  }
}
function waitForRestartAfterLogout(pending = state.actions.restart) {
  if (!pending || pending.cancelled || pending.startedAt === null || state.actions.restart !== pending) return false;
  if (pending.authExpired) return true;
  // 旧实例开始停机或不可达时退回登录页并停掉轮询与流，保留本次重启跟踪直到 health 确认服务恢复。
  pending.authExpired = true;
  resetLogin(t(updateReconnect), 'info', { keepAction: 'restart' });
  pending.authGeneration = state.authGeneration;
  return true;
}
function waitForRestartOnUnavailable(generation) {
  const pending = state.actions.restart;
  if (!pending || pending.cancelled || pending.startedAt === null || pending.authGeneration !== generation) {
    return false;
  }
  return waitForRestartAfterLogout(pending);
}
function handleRestartLifecycle(item) {
  const pending = state.actions.restart;
  if (!pending || pending.cancelled || item.operation !== 'restart') return;
  if (item.phase !== 'stopping') return;
  if (pending.startedAt === null) {
    if (Number.isFinite(item.started_at)) (pending.earlyStopping ||= new Set()).add(item.started_at);
    return;
  }
  if (Number.isFinite(item.started_at) && item.started_at !== pending.startedAt) return;
  waitForRestartAfterLogout(pending);
}
async function watchInstanceRestart(pending) {
  const maxDeadline = performance.now() + pending.saveTimeout + pending.recoveryTimeout;
  let deadline = maxDeadline;
  while (!pending.cancelled && state.actions.restart === pending &&
         pending.authGeneration === state.authGeneration && performance.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    if (pending.cancelled || state.actions.restart !== pending || pending.authGeneration !== state.authGeneration) return;
    let health = null;
    try {
      health = await readInstanceHealth();
    } catch {
      // 旧进程停机与新监听器启动之间暂时无法访问。
    }
    if (pending.cancelled || state.actions.restart !== pending || pending.authGeneration !== state.authGeneration) return;
    const replaced = !!(health?.instance_id && pending.instanceId && health.instance_id !== pending.instanceId);
    if (replaced && health.ready !== false) {
      clearAction('restart');
      resetLogin(t('olivos_is_back_online_sign_in_again'), 'success');
      return;
    }
    if (replaced || !health) {
      waitForRestartAfterLogout(pending);
      if (pending.cancelled || state.actions.restart !== pending || pending.authGeneration !== state.authGeneration) return;
    } else if (health.instance_id === pending.instanceId) {
      deadline = Math.min(maxDeadline, performance.now() + pending.recoveryTimeout);
    }
  }
  if (state.actions.restart === pending && pending.authGeneration === state.authGeneration && !pending.cancelled) {
    const authExpired = pending.authExpired;
    clearAction('restart');
    const timeoutMessage = t('timed_out_waiting_for_the_operation_check_the');
    if (authExpired) {
      resetLogin(timeoutMessage, 'error');
    } else {
      showActionResult('restart', timeoutMessage, { page: pending.page, rejected: true });
    }
  }
}

const updateChannels = { latest: 'stable', beta: 'beta' };
// 下载（含镜像）、接口请求和 Booter 预检先于保存与换代预算。
const updatePreparationTimeout = (45 + 3) * 60 * 1000;
const updateUnsupported = 'self_update_is_unavailable_in_this_mode_use_the';
const updateBusy = 'olivos_is_updating_try_again_later';
const updateRecoveryFailure = 'timed_out_waiting_for_the_update_result_check';
const updateReconnect = 'olivos_is_restarting_waiting_to_reconnect';
const updateSources = {
  tray: 'started_from_the_tray', webui_local: 'started_from_the_local_webui', webui_remote: 'started_from_a_remote_webui', webui: 'started_from_the_webui',
};
const updateCancellationReasons = {
  user_cancelled: 'update_stopped_olivos_is_still_running', unsupported: updateUnsupported,
  timeout: 'saving_timed_out_the_update_was_cancelled', update_helper_unavailable: 'the_updater_exited_the_update_was_cancelled',
  stop_requested: 'olivos_is_stopping_the_update_was_cancelled',
};
const updateStages = {
  checking: 'checking_update_details',
  downloading: 'downloading_the_update',
  extracting: 'extracting_the_update',
  preparing: 'preparing_to_install_the_update',
  authorizing: 'administrator_permission_required_confirm_the',
  saving: 'saving_and_restarting_olivos',
  cancelling: 'stopping_the_update',
};
const cancellingProgress = { stage: 'cancelling', key: updateStages.cancelling };
const updateCheckMessages = {
  latest: 'check_complete_you_are_on_the_latest_version',
  ahead: 'your_version_is_newer_than_this_channel_no',
  error: 'update_check_failed_check_your_network',
  unsupported: updateUnsupported,
  busy: updateBusy,
  settings_error: 'could_not_save_the_update_channel_the_previous',
};
const updateInstallMessages = {
  download_failed: 'no_download_source_provided_a_usable_update',
  error: 'could_not_prepare_the_update_check_the_logs',
  permission_denied: 'update_cancelled_olivos_is_still_running_check',
  uac_cancelled: 'windows_authorization_cancelled_olivos_is_still',
  stale: 'this_update_is_no_longer_available_to_install',
  busy: updateBusy,
  initializing: 'olivos_is_initializing_try_again_shortly',
  unsupported: updateUnsupported,
};
let updateSettingsRequest = 0;

function waitForUpdateAfterLogout() {
  const pending = state.actions.update;
  if (!pending?.offer || !pending.requestId) return false;
  if (pending.authExpired) return true;
  // 旧实例开始停机就清除登录状态，保留本次更新，直到公开 health 确认服务恢复。
  pending.authExpired = true;
  pending.progress = { stage: 'reconnecting', key: updateReconnect };
  resetLogin(t(updateReconnect), 'info', { keepUpdate: true });
  return true;
}

let updateSpeedTimer;

function renderUpdateDownload(progress) {
  const meter = $('update-progress');
  const counts = $('update-counts');
  const speed = $('update-speed');
  const download = $('update-download');
  const visible = progress?.stage === 'downloading';
  if (visible) {
    showWithMotion(download, { durationMs: 200 });
  } else {
    clearTimeout(updateSpeedTimer);
    hideWithMotion(download, {
      durationMs: 140,
      onHidden: () => {
        if (counts.textContent) counts.textContent = '';
        speed.textContent = '';
        meter.removeAttribute('value');
      },
    });
    return;
  }
  const { downloaded, total } = progress;
  speed.textContent = progress.speed == null ? t('measuring_download_speed') : t('download_speed', { 0: formatRate(progress.speed) });
  let text;
  if (Number.isSafeInteger(total) && total > 0 && total >= downloaded) {
    meter.max = total;
    meter.value = downloaded;
    const percent = Math.floor(downloaded * 100 / total);
    text = `${formatBytes(downloaded)} / ${formatBytes(total)} · ${percent}%`;
  } else {
    meter.removeAttribute('value');
    text = t('downloaded_total_size_unknown', { 0: formatBytes(downloaded) });
  }
  if (counts.textContent !== text) counts.textContent = text;
}

function matchesInstall(pending, item) {
  return !!pending?.offer && item.request_id === pending.requestId &&
    (!item.instance_id || item.instance_id === pending.instanceId) &&
    (pending.startedAt == null || item.started_at == null || item.started_at === pending.startedAt);
}

function handleUpdateProgress(item) {
  const pending = state.actions.update;
  if (!matchesInstall(pending, item) || pending.stopRequested || item.sequence <= pending.progressSequence) return;
  const { stage, attempt = 0, downloaded = 0 } = pending.progress;
  if (['authorizing', 'cancelling', 'saving', 'reconnecting'].includes(stage)) return;
  if (stage === 'preparing' && item.status !== 'authorizing') return;
  const next = item.status;
  if (next === 'downloading') {
    if (!Number.isSafeInteger(item.attempt) || item.attempt < 1 || item.attempt < attempt ||
        !Number.isSafeInteger(item.downloaded) || item.downloaded < 0) return;
    // 解压失败后可切换镜像，只有新镜像才能从头下载。
    if (item.attempt === attempt && (stage === 'extracting' || item.downloaded < downloaded)) return;
    pending.progress = {
      stage: next, attempt: item.attempt, downloaded: item.downloaded, total: item.total,
      speed: item.speed_bps ?? null,
      key: item.attempt > 1 ? 'downloading_the_update_from_mirror' : updateStages.downloading,
      values: { 0: item.attempt - 1 },
    };
    clearTimeout(updateSpeedTimer);
    const sample = pending.progress;
    updateSpeedTimer = setTimeout(() => {
      if (state.actions.update === pending && pending.progress === sample) {
        sample.speed = 0;
        renderUpdateDownload(sample);
      }
    }, 3000);
  } else if (['extracting', 'preparing', 'authorizing'].includes(next) || (next === 'checking' && !stage)) {
    const remote = next === 'authorizing' && !state.instance?.local_access;
    const key = remote ? 'confirm_the_windows_prompt_on_the_olivos_host' : updateStages[next];
    pending.progress = { stage: next, attempt, key };
  } else {
    return;
  }
  if (item.install_tag) pending.offer.install_tag = item.install_tag;
  if (item.channel) pending.offer.channel = item.channel;
  pending.progressSequence = item.sequence;
  renderUpdateStatus();
}

function showUpdateSaving(pending) {
  if (pending.authExpired || ['saving', 'cancelling'].includes(pending.progress.stage)) return;
  pending.progress = { stage: 'saving', key: updateStages.saving };
  renderUpdateStatus();
}

function renderUpdateStatus() {
  const settings = state.updateSettings;
  const channel = settings?.channel;
  const channelLabel = updateChannels[channel];
  const phase = state.instance?.operation?.phase;
  const pending = state.actions.update;
  const blocked = !!pending || busyInstancePhases.includes(phase);
  const checkBtn = $('check-update');
  const toggleBtn = $('update-channel-toggle');
  checkBtn.disabled = blocked;
  checkBtn.classList.toggle('is-checking', Boolean(pending && !pending.offer));
  toggleBtn.disabled = blocked || !settings;
  if (blocked && activeSplitMenu === $('update-split')) closeSplitMenu();
  const stop = $('update-stop');
  const stopWasHidden = stop.hidden;
  const stopWasDisabled = stop.disabled;
  const stopShouldHide = !pending?.offer || !Number.isFinite(pending.startedAt) || pending.authExpired || phase === 'stopping';
  const stopText = t((pending?.stopRequested || pending?.progress.stage === 'cancelling') ? 'stopping' : 'stop_update');
  const prevStopText = stop.textContent;
  stop.hidden = stopShouldHide;
  const stopping = pending?.stopRequested || pending?.progress.stage === 'cancelling';
  stop.disabled = stop.hidden || stopping;
  if (stopText !== prevStopText) stop.textContent = stopText;
  if (stopWasHidden && !stopShouldHide) {
    $('update-split')?.querySelector('.update-stop-ghost')?.remove();
    restartMotionClass(stop, 'is-entering', 180);
  } else if (!stopWasHidden && stopShouldHide) {
    // stop.hidden 已同步置 true（满足测试即时断言 not stop.is_displayed()），仅用视觉残影做淡出。
    const ms = document.hidden ? 0 : motionMs(140);
    if (ms > 0) {
      const split = $('update-split');
      if (split) {
        split.querySelector('.update-stop-ghost')?.remove();
        const ghost = rawElement('span', prevStopText || stopText, {
          class: stopWasDisabled ? 'update-stop-ghost is-disabled' : 'update-stop-ghost',
          'aria-hidden': 'true',
        });
        split.append(ghost);
        window.setTimeout(() => ghost.remove(), ms + 24);
      }
      restartMotionClass(checkBtn, 'is-returning', 200);
      restartMotionClass(toggleBtn, 'is-returning', 200);
    }
  }
  for (const button of $('update-channel-menu').children) {
    button.setAttribute('aria-checked', String(button.dataset.updateChannel === channel));
  }
  const channelText = channelLabel ? t('channel', { 0: t(channelLabel) }) : '';
  if ($('update-channel-current').textContent !== channelText) $('update-channel-current').textContent = channelText;
  const scoped = !state.updateMessage?.channel || state.updateMessage.channel === channel ? state.updateMessage : null;
  const progress = stopping ? cancellingProgress : pending?.progress;
  const { key, values, detail } = progress || scoped || (settings?.error
    ? { key: 'could_not_read_update_settings', values: { 0: settings.error } }
    : { key: state.updateAvailable ? 'an_update_is_available' : settings?.supported === false
      ? updateUnsupported : 'no_new_version_notification_has_been_received' });
  const message = t(key, values) + (detail ? ` ${detail}` : '');
  const details = [];
  if (pending?.offer?.install_tag) details.push(t('target', { 0: pending.offer.install_tag }));
  if (pending?.source) details.push(t(updateSources[pending.source] || updateSources.webui));
  const meta = $('update-details');
  meta.hidden = !details.length;
  const description = details.join(' / ');
  if (meta.textContent !== description) meta.textContent = description;
  if ($('update-message').textContent !== message) $('update-message').textContent = message;
  renderUpdateDownload(progress);
  $('update-install').disabled = blocked || !state.instance?.ready;
  $('update-initializing').hidden = !!state.instance?.ready;
  if (state.updateOffer) renderUpdateOffer(state.updateOffer);
}

function renderUpdateOffer(offer) {
  $('update-from').textContent = offer.current_tag;
  $('update-to').textContent = offer.install_tag;
  $('update-dialog-channel').textContent = t(updateChannels[offer.channel]);
}

function applyUpdateSettings(settings) {
  const previous = state.updateSettings;
  if (settings.channel !== previous?.channel) {
    if (state.updateMessage?.channel && state.updateMessage.channel !== settings.channel) state.updateMessage = null;
    if (previous) state.updateAvailable = false;
    if (state.updateOffer && state.updateOffer.channel !== settings.channel) $('update-dialog').close();
  }
  state.updateSettings = settings;
}

async function refreshUpdateSettings() {
  const request = ++updateSettingsRequest;
  const settings = await api('/api/update/settings');
  if (request !== updateSettingsRequest) return;
  applyUpdateSettings(settings);
  renderUpdateStatus();
}

function setUpdateMessage(key, { values, detail, rejected = false, page = state.page, channel = state.updateSettings?.channel } = {}) {
  state.updateMessage = { key, values, detail, channel };
  renderUpdateStatus();
  if (rejected) notify(t(key, values) + (detail ? ` ${detail}` : ''), {
    kind: key === updateUnsupported ? 'warning' : 'error', page,
  });
}

function finishUpdate(result) {
  const pending = state.actions.update;
  if (!pending || !result.request_id || (result.type === 'update_install_result') !== !!pending.offer) return;
  if (!pending.requestId) {
    pending.earlyResults.set(result.request_id, result);
    return;
  }
  if (pending.offer ? !matchesInstall(pending, result) : result.request_id !== pending.requestId) return;
  if (result.status === 'installing') {
    pending.instanceId = result.instance_id;
    pending.deadline = performance.now() + (result.save_timeout + result.recovery_timeout) * 1000;
    showUpdateSaving(pending);
    return;
  }
  if (!pending.offer && result.status === 'available' && result.candidate_id && result.install_tag && result.current_tag) {
    clearAction('update');
    state.updateOffer = result;
    setUpdateMessage('an_update_is_available', { channel: result.channel });
    openDialogSmooth($('update-dialog'));
    return;
  }
  const messages = pending.offer ? updateInstallMessages : updateCheckMessages;
  const key = messages[result.status] || messages.error;
  if (pending.offer) {
    finishInstall(pending, key);
  } else {
    clearAction('update');
    const readError = result.status === 'settings_error' && result.channel && result.error;
    setUpdateMessage(readError ? '{0}' : key, {
      values: readError ? { 0: readError } : undefined,
      detail: readError ? null : result.error,
      page: pending.page,
      channel: result.channel,
      rejected: !['latest', 'ahead'].includes(result.status),
    });
  }
}

function trackUpdate(pending) {
  const instance = state.instance;
  pending.deadline = performance.now() + updatePreparationTimeout +
    (instance.save_timeout + instance.update_recovery_timeout) * 1000;
  watchUpdatedInstance(pending).catch(notifyError);
}

// 只跟随主控已接受的安装；不代替其他客户端提交安装，也不接管它的确认弹窗。
function followUpdate(item) {
  if (!item.request_id || !state.instance || (item.instance_id && item.instance_id !== state.instance.instance_id)) return;
  let pending = state.actions.update;
  if (!matchesInstall(pending, item)) {
    if (pending) clearAction('update');
    if ($('update-dialog').open) $('update-dialog').close();
    state.updateOffer = null;
    state.updateMessage = null;
    pending = { requestId: item.request_id, instanceId: state.instance.instance_id, page: state.page,
      offer: {}, progress: { key: updateStages.checking }, progressSequence: 0 };
    state.actions.update = pending;
    trackUpdate(pending);
  }
  if (Number.isFinite(item.started_at)) pending.startedAt = item.started_at;
  if (!pending.progress.stage) pending.progress.key = updateStages.checking;
  if (item.source) pending.source = item.source;
  if (item.install_tag) pending.offer.install_tag = item.install_tag;
  if (item.channel) pending.offer.channel = item.channel;
  syncRestartButton();
  renderUpdateStatus();
}

function restoreUpdate(snapshot) {
  if (!snapshot || snapshot.instance_id !== state.instance?.instance_id || snapshot.sequence <= state.updateSequence) return;
  state.updateSequence = snapshot.sequence;
  if (snapshot.status === 'cancelled') {
    const pending = state.actions.update;
    if (matchesInstall(pending, snapshot)) {
      finishInstall(pending, updateEndMessage(snapshot));
    } else if (!pending) {
      state.updateMessage = { key: updateEndMessage(snapshot), channel: snapshot.channel };
      renderUpdateStatus();
    }
    return;
  }
  followUpdate(snapshot);
  if (['cancelling', 'saving', 'stopping'].includes(snapshot.status)) {
    const pending = state.actions.update;
    if (snapshot.save_timeout != null && snapshot.recovery_timeout != null) {
      pending.deadline = performance.now() + (snapshot.save_timeout + snapshot.recovery_timeout) * 1000;
    }
    handleUpdateLifecycle({ ...snapshot, operation: 'update', phase: snapshot.status });
  } else {
    handleUpdateProgress(snapshot);
  }
}

function updateEndMessage(item) {
  return updateCancellationReasons[item.reason] || updateInstallMessages[item.install_status] ||
    'the_update_was_cancelled_check_the_logs_for';
}

function handleUpdateLifecycle(item) {
  if (item.operation === 'update' && item.sequence && (item.phase === 'preparing' ||
      (['saving', 'cancelling'].includes(item.phase) && state.actions.update?.startedAt == null))) {
    followUpdate(item);
  }
  const pending = state.actions.update;
  if (!matchesInstall(pending, item)) return;
  // 只推进已接管的生命周期。若漏收 preparing，进度或旁路拒绝不能挡住随后补到的安装快照。
  if (item.operation === 'update' && item.sequence) state.updateSequence = item.sequence;
  if ((item.operation === 'update' && item.phase === 'cancelled') || item.operation === 'stop') {
    finishInstall(pending, updateEndMessage(item));
  } else if (item.operation === 'update' && item.phase === 'cancelling') {
    pending.progress = cancellingProgress;
    renderUpdateStatus();
  } else if (item.operation === 'update' && item.phase === 'stopping') {
    waitForUpdateAfterLogout();
  } else if (item.operation === 'update' && item.phase === 'saving') {
    showUpdateSaving(pending);
  }
}

function finishInstall(pending, key) {
  const stopped = key === updateCancellationReasons.user_cancelled;
  clearAction('update');
  if (pending.authExpired) resetLogin(t(key), stopped ? 'info' : 'error');
  else setUpdateMessage(key, { rejected: !stopped, page: pending.page, channel: pending.offer.channel });
}

async function stopUpdate() {
  const pending = state.actions.update;
  if (!pending?.offer || $('update-stop').disabled) return;
  pending.stopRequested = true;
  renderUpdateStatus();
  try {
    // 202 仅表示已入队，等主控确认后再结束跟踪。
    await api('/api/update/cancel', {
      method: 'POST', body: { request_id: pending.requestId, started_at: pending.startedAt },
      signal: AbortSignal.timeout(10000),
    });
  } catch (error) {
    if (state.actions.update !== pending || pending.authExpired) return;
    const inactive = error.code === 'update_inactive';
    if (inactive) await refreshStatus().catch(notifyError);
    if (state.actions.update !== pending || pending.authExpired || pending.progress.stage === 'cancelling') return;
    pending.stopRequested = false;
    renderUpdateStatus();
    if (inactive) notify(t('the_update_has_ended_or_olivos_is_restarting_it'), { kind: 'warning' });
    else notify(t('could_not_confirm_the_request_to_stop_the_update', { 0: error.message }), { kind: 'error' });
  }
}

async function requestUpdate(path, method, body, progress, offer = null) {
  if (state.actions.update) return;
  const instance = state.instance;
  const requestId = offer ? Array.from(crypto.getRandomValues(new Uint8Array(16)),
    (byte) => byte.toString(16).padStart(2, '0')).join('') : null;
  const pending = { offer, instanceId: instance?.instance_id, requestId,
    earlyResults: offer ? null : new Map(), page: state.page, authExpired: false, timer: null,
    progress: { key: progress }, progressSequence: 0 };
  state.actions.update = pending;
  state.updateMessage = null;
  renderUpdateStatus();
  notify(t(progress));
  syncRestartButton();
  if (offer) {
    body = { ...body, attempt_id: requestId };
    trackUpdate(pending);
  } else {
    pending.timer = setTimeout(() => {
      clearAction('update');
      setUpdateMessage('timed_out_waiting_for_the_operation_check_the', { rejected: true, page: pending.page });
      refreshUpdateSettings().catch(notifyError);
    }, 45000);
  }
  try {
    const response = await api(path, { method, body, signal: AbortSignal.timeout(10000) });
    if (state.actions.update !== pending || offer) return;
    pending.requestId = response.request_id;
    const earlyResult = pending.earlyResults.get(pending.requestId);
    pending.earlyResults.clear();
    if (earlyResult) finishUpdate(earlyResult);
  } catch (error) {
    if (state.actions.update !== pending) return;
    if (offer) {
      // 没有明确拒绝就继续查验：服务端可能已接收安装，只有响应在途中丢失。
      if (error.status >= 400 && error.status < 500 && error.status !== 408) {
        finishInstall(pending, error.message);
      } else if (pending.progress.key === progress) {
        pending.progress = { key: 'no_installation_response_received_checking_the' };
        renderUpdateStatus();
      }
      return;
    }
    clearAction('update');
    setUpdateMessage('{0}', { values: { 0: error.message || String(error) }, rejected: true, page: pending.page });
  }
}

async function watchUpdatedInstance(pending) {
  while (state.actions.update === pending && performance.now() < pending.deadline) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    if (state.actions.update !== pending) return;
    if (performance.now() >= pending.deadline) break;
    let health;
    try {
      health = await readInstanceHealth();
    } catch {
      // 旧进程退出与新监听器启动之间可能暂时无法访问。
    }
    if (state.actions.update !== pending) return;
    if (performance.now() >= pending.deadline) break;
    const replaced = health?.instance_id && pending.instanceId && health.instance_id !== pending.instanceId;
    if (replaced && health.ready === true && health.update_request_id === pending.requestId) {
      const installedTag = health.release_tag || pending.offer.install_tag || health.version;
      resetLogin(t('updated_to_sign_in_again', { 0: installedTag }), 'success');
      loadPublicVersion();
      return;
    }
    // 旧版 health 只能证明服务换代，不能证明更新成功。
    if (replaced && health.status === 'OK' && !Object.hasOwn(health, 'ready') &&
        !Object.hasOwn(health, 'update_request_id')) {
      resetLogin(t('the_service_restarted_this_version_cannot'), 'info');
      loadPublicVersion();
      return;
    }
    // 停机事件可能随旧连接一起丢失；仅一次 health 超时不能判定保存已结束。
    if (replaced || (!health && pending.progress.stage === 'saving' &&
        state.streams.get('events')?.socket?.readyState !== WebSocket.OPEN)) {
      waitForUpdateAfterLogout();
    }
  }
  if (state.actions.update !== pending) return;
  finishInstall(pending, updateRecoveryFailure);
}
async function onPluginsEvent(item) {
  // 纯优先级调整不重载插件，只刷新列表，保留已打开的插件页面。
  if (item.priority_only) {
    await loadPlugins();
    return;
  }
  if (!item.ready) {
    // 加载器未就绪时会广播空列表。只有宿主当前也确实为空才收起菜单和页面；
    // 会话重连回放旧事件时宿主仍有插件，忽略以免长时间运行后丢页。
    const generation = ++state.pluginListGeneration;
    const result = await api('/api/plugins');
    if (generation !== state.pluginListGeneration) return;
    if (Object.keys(result.shallow_plugin_data_dict || {}).length) return;
    finishTkPreview(false);
    if (state.page === 'plugins') await loadTkBridgeSettings();
    suspendPluginPages();
    return;
  }
  await restorePluginsAfterReload();
  if (state.page === 'plugins') await Promise.all([loadTkBridgeSettings(), loadScheduleSettings(true)]);
  finishAction('reload', {
    started_at: item.started_at,
    message: t('plugin_reload_complete_plugins_are_loaded', {
      0: Object.keys(state.plugins).length,
    }),
  });
}
async function handleEvent(item) {
  if ((item.type === 'instance_lifecycle' && item.operation === 'update') || item.type === 'update_progress' ||
      item.type === 'update_install_result') {
    if (item.sequence <= state.updateSequence) return;
  }
  if (item.type === 'plugins') {
    const run = () => onPluginsEvent(item);
    state.pluginEventChain = state.pluginEventChain.then(run, run);
    await state.pluginEventChain;
  } else if (item.type === 'instance_lifecycle') {
    const busy = item.reason === 'instance_busy';
    if (!busy) {
      if (state.instance) state.instance.operation = item;
      syncRestartButton();
      renderUpdateStatus();
      handleUpdateLifecycle(item);
      handleRestartLifecycle(item);
    }
    if (item.operation === 'restart' && item.phase === 'cancelled') {
      finishAction('restart', { started_at: item.started_at,
        message: busy ? t('olivos_is_restarting_or_updating_try_again_later') : t('restart_cancelled_check_the_log_for_save_or'),
        rejected: true });
    }
  } else if (item.type === 'tk_bridge_status') {
    if (state.page === 'plugins') await loadTkBridgeSettings();
  } else if (item.type === 'plugin_schedule_status') {
    if (state.page === 'plugins' && !state.scheduleSaving) await loadScheduleSettings(true);
  } else if (item.type === 'plugin_schedule_lifecycle_rejected' && item.operation === 'restart') {
    const pending = state.actions.reload;
    if (pending && Number.isFinite(item.started_at) &&
        (pending.startedAt === null || item.started_at === pending.startedAt)) {
      const tasks = (item.tasks || []).map((task) => `${task.namespace}/${task.task_id}`).join(t('text_5'));
      const reason = t(item.reason === 'timeout' ? 'timed_out_waiting_for_scheduled_tasks_to_exit' : 'the_plugin_loader_is_busy');
      finishAction('reload', { started_at: item.started_at, message: t('this_reload_was_canceled', {
        0: reason, 1: tasks ? t('text_8', { 0: tasks }) : '',
      }), rejected: true });
    }
  } else if (item.type === 'accounts') {
    await loadAccounts();
    if (state.page === 'accounts') await refreshStatus();
    if (state.page === 'accounts') loadAccountNicknames().catch(notifyError);
    await loadTerminals();
  } else if (item.type === 'init') await loadTerminals();
  else if (item.type === 'qrcode' || item.type === 'qrcode_url') {
    await loadTerminals();
    const terminal = state.terminals.find((t) => t.hash === item.hash && t.model === item.model);
    if (terminal) await showQRCode(terminal);
  } else if (item.type === 'update_check_result') {
    if (!item.request_id && item.status === 'available' && !state.actions.update) {
      state.updateMessage = null;
      notify(t('an_olivos_update_is_available'), { page: 'dashboard' });
    }
    if (state.updateSettings && Object.hasOwn(updateChannels, item.channel)) {
      ++updateSettingsRequest;
      applyUpdateSettings({ ...state.updateSettings, channel: item.channel, current_tag: item.current_tag });
    }
    if (['available', 'latest', 'ahead', 'error', 'unsupported'].includes(item.status)) {
      state.updateAvailable = item.status === 'available';
    }
    finishUpdate(item);
    renderUpdateStatus();
    await refreshUpdateSettings();
  } else if (item.type === 'update_progress') {
    handleUpdateProgress(item);
  } else if (item.type === 'update_install_result') {
    finishUpdate(item);
  } else if (item.type === 'plugin_reply' && state.requests.has(item.request_id)) {
    const entry = state.frames.get(state.requests.get(item.request_id));
    state.requests.delete(item.request_id);
    if (entry && entry.namespace === item.namespace) {
      postToFrame(entry, {
        type: 'olivos:plugin_reply',
        request_id: item.request_id,
        payload: item.payload,
      });
    }
  } else if (item.type === 'open_page' && safeURL(item.url)) {
    await openExternalPage(item);
  } else if (item.type === 'themes') {
    showThemesReloadNotice();
  } else if (
    item.type === 'market_task_progress' ||
    item.type === 'market_task_done' ||
    item.type === 'market_task_failed'
  ) {
    await handleMarketTaskEvent(item);
  }
}
function eventBatch(items) {
  let nicknamesChanged = false;
  for (const item of items) {
    if (state.seenEvents.has(item.sequence)) continue;
    state.seenEvents.add(item.sequence);
    if (state.seenEvents.size > state.limit * 2) {
      state.seenEvents.delete(state.seenEvents.values().next().value);
    }
    if (item.type === 'account_nicknames') {
      if (!/^[0-9a-f]{32}$/.test(item.hash) || typeof item.nickname !== 'string') continue;
      if (item.nickname) state.accountNicknames[item.hash] = item.nickname;
      else delete state.accountNicknames[item.hash];
      nicknamesChanged = true;
      continue;
    }
    handleEvent(item).catch(notifyError);
    if (!state.token) return;
  }
  if (nicknamesChanged) {
    accountNicknameVersion++;
    if (state.page === 'accounts') renderAccounts();
  }
}

async function refreshLocalizedSchema() {
  if (!state.token) return;
  try {
    const schema = await api('/api/accounts/schema');
    if (state.token) state.schema = schema;
  } catch (error) {
    if (!error.authHandled && !error.authObsolete) throw error;
  }
}

function localizedPageTitle() {
  if (state.page === 'plugin-page') {
    if (state.externalPage) return state.externalPage.title || t('plugin_pages');
    const entry = state.frames.get(frameKey(state.frameNamespace, state.framePath));
    return entry?.frame.title || t('plugin_pages');
  }
  return titles[state.page] ? t(titles[state.page]) : t('plugin_pages');
}

function redrawLocalizedUi() {
  updateSidebarToggle();
  setPageTitle(localizedPageTitle());
  renderUpdateStatus();
  if (state.actions.update?.authExpired || state.actions.restart?.authExpired) {
    $('login-error').textContent = t(updateReconnect);
  }
  if (state.connectionStatus) $('connection').textContent = t(state.connectionStatus);
  updateLogFilter();
  updateLogViewControl();
  updateLogFormatControl();
  updateTerminalViewControl();
  renderLogs();
  renderTerminalLogs();
  renderTerminals();
  updateNotificationBadge();
  if (state.page === 'notifications') renderNotifications();
  if (state.accounts.length || state.savedAccounts.length) renderAccounts();
  $('accounts-dirty').textContent = state.dirty ? t('unsaved_changes') : '';
  syncAccountsDirtyBar();
  if (state.token) {
    refreshLocalizedSchema().then(() => {
      if (!state.token) return;
      if (state.accounts.length || state.savedAccounts.length) renderAccounts();
    }).catch(notifyError);
  }
  renderPlugins();
  if ($('plugin-accounts-dialog')?.open) renderPluginAccountsDialog();
  if ($('account-plugins-dialog')?.open) renderAccountPluginsDialog();
  renderPluginNavigation();
  renderOpkFiles();
  renderOpkBatch();
  if (state.market.initialized) renderMarketPage();
  if ($('plugin-market-settings-dialog')?.open) renderMarketSettingsDialog();
  if (state.scheduleSettings) applyScheduleSettings(state.scheduleSettings, true, true);
  else renderScheduleSettings();
  renderTkBridgeSettings();
  if (state.statistics) renderStatistics(state.statistics);
  else if (state.statisticsReason) showStatisticsUnavailable(state.statisticsReason);
  if (state.performanceStatistics) renderPerformanceStatistics(state.performanceStatistics);
  else if (state.performanceStatisticsReason) {
    showPerformanceStatisticsUnavailable(state.performanceStatisticsReason);
  }
  if (state.performanceProcesses) renderProcessTree(state.performanceProcesses);
  if (state.uptimeClock) updateUptime(performance.now());
  syncReloadButtons();
  syncSettingsLanguageControl();
  if (state.page === 'settings' || state.settings?.data) renderSettingsLocalizedUi();
  if (state.token && !$('shell').hidden) refreshStatus().catch(notifyError);
}
window.addEventListener('olivos:language-changed', redrawLocalizedUi);
window.addEventListener('olivos:themes-changed', () => {
  $('theme-list')?.replaceChildren();
  if (state.page === 'themes') renderThemes();
});

$('login-form').addEventListener('submit', login);
bind('themes-reload-button', () => window.location.reload());
bind('logout', logout);
bind('performance-processes-refresh', () => refreshPerformanceProcesses());
bind('performance-nav-toggle', togglePerformanceNav);
bind('performance-nav-close', () => setPerformanceNavOpen(false));
bind('performance-nav-backdrop', () => setPerformanceNavOpen(false));
document.addEventListener('keydown', trapPerformanceNavFocus);
bind('plugin-pages-close', closePluginPages);
bind('plugin-pages-rail', () => setPluginPagesOpen(!state.pluginPagesOpen));
document.addEventListener('pointerdown', (event) => {
  if (state.pluginPagesOpen) {
    const target = event.target;
    if (!(target instanceof Element && target.closest('#plugin-pages-rail, #plugin-navigation'))) {
      setPluginPagesOpen(false, { restoreFocus: false });
    }
  }
  const popover = $('plugin-options-popover');
  if (popover && !popover.hidden) {
    const target = event.target;
    if (!(target instanceof Element && target.closest('#plugin-options-toggle, #plugin-options-popover, .select-menu'))) {
      setPluginOptionsOpen(false);
    }
  }
});
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  if (state.pluginPagesOpen) {
    event.preventDefault();
    setPluginPagesOpen(false);
    return;
  }
  const popover = $('plugin-options-popover');
  if (popover && !popover.hidden && !selectMenuState.select && !document.querySelector('dialog[open]')) {
    event.preventDefault();
    setPluginOptionsOpen(false, { restoreFocus: true });
  }
});
window.addEventListener('resize', () => {
  if (state.pluginPagesOpen) positionPluginPagesFlyout();
});
document.querySelectorAll('[data-performance-window]').forEach((button) => {
  button.addEventListener('click', () => {
    const key = button.dataset.performanceWindow;
    if (!performanceWindowKeys.includes(key) || button.disabled) return;
    state.performanceWindow = key;
    if (state.performanceStatistics) renderPerformanceStatistics(state.performanceStatistics);
  });
});
document.querySelectorAll('[data-performance-category]').forEach((button) => {
  button.addEventListener('click', () => {
    setPerformanceCategory(button.dataset.performanceCategory, {
      refreshProcesses: true,
      reveal: true,
    });
    setPerformanceNavOpen(false);
  });
  button.addEventListener('keydown', (event) => {
    const direction = {
      ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1,
    }[event.key];
    if (!direction) return;
    event.preventDefault();
    const buttons = [...document.querySelectorAll('[data-performance-category]')];
    const index = buttons.indexOf(button);
    const next = buttons[(index + direction + buttons.length) % buttons.length];
    setPerformanceCategory(next.dataset.performanceCategory, {
      refreshProcesses: true,
      reveal: true,
    });
    next.focus();
  });
});
bind('sidebar-toggle', toggleSidebar);
bind('sidebar-close', () => setSidebarOpen(false));
bind('sidebar-backdrop', () => setSidebarOpen(false));
document.addEventListener('keydown', (ev) => {
  if (ev.key !== 'Escape') return;
  if (state.accountDragging || pendingAccountDrag || activeSplitMenu) {
    ev.preventDefault();
    if (state.accountDragging || pendingAccountDrag) finishAccountDrag(false);
    else closeSplitMenu(true);
    return;
  }
  if (state.performanceNavOpen) {
    ev.preventDefault();
    setPerformanceNavOpen(false);
    return;
  }
  if (!state.sidebarOpen) return;
  ev.preventDefault();
  setSidebarOpen(false);
});
document.addEventListener('click', (ev) => {
  if (!state.sidebarOpen || !ev.target.closest('#plugin-links .plugin-link-external')) return;
  setSidebarOpen(false, { restoreFocus: false });
});
document
  .querySelectorAll('[data-page]')
  .forEach((node) =>
    node.addEventListener('click', () => navigate(node.dataset.page).catch(notifyError)),
  );
document
  .querySelectorAll('[data-close]')
  .forEach((node) => node.addEventListener('click', () => closeDialogSmooth($(node.dataset.close))));
document.addEventListener('cancel', (event) => {
  const dialog = event.target;
  if (typeof HTMLDialogElement === 'undefined' || !(dialog instanceof HTMLDialogElement) || dialog.id === 'account-delete-dialog') return;
  event.preventDefault();
  closeDialogSmooth(dialog);
}, true);
if ($('terminal-options')) {
  const termOpts = $('terminal-options');
  termOpts.querySelector('summary')?.addEventListener('click', (event) => {
    if (termOpts.open && termOpts.classList.contains('is-closing')) {
      event.preventDefault();
      window.clearTimeout(terminalOptionsCloseTimer);
      termOpts.classList.remove('is-closing');
    } else if (termOpts.open) {
      event.preventDefault();
      closeDetailsSmooth(termOpts);
    } else {
      window.clearTimeout(terminalOptionsCloseTimer);
      termOpts.classList.remove('is-closing');
    }
  });
  document.addEventListener('pointerdown', (event) => {
    if (termOpts.open && !termOpts.contains(event.target)) closeDetailsSmooth(termOpts);
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && termOpts.open && !selectMenuState.select && !document.querySelector('dialog[open]')) {
      closeDetailsSmooth(termOpts);
    }
  });
}
bind('account-delete-cancel', () => finishAccountDeletion());
bind('account-delete-confirm', () => finishAccountDeletion(true));
bind('account-delete-dialog', (event) => {
  event.preventDefault();
  finishAccountDeletion();
}, 'cancel');
bind('add-account', () => editAccount(null));
bind('account-add-general', () => {
  closeSplitMenu(true);
  editAccount(null);
});
bind('account-add-qr', () => {
  closeSplitMenu(true);
  if (state.dirty && !confirm(t('quick_qr_creation_will_also_save_and_apply_the'))) return;
  return startQrBind(createScannedAccount);
});
bind('account-qr-fill', () => startQrBind(fillScannedAccount));
bind('qr-qq-jump', () => {
  if (state.qr) state.qr.skipBeforeUnloadUntil = Date.now() + 2500;
});
bind('qr-toggle-code', toggleQrBindCode);
bind('qr-confirm-accept', () => state.qr?.resolveConfirm?.(true));
bind('qr-confirm-skip', () => state.qr?.resolveConfirm?.(false));
bind('qr-refresh', () => {
  if (state.qr?.apply) return startQrBind(state.qr.apply);
});
$('qr-dialog').addEventListener('close', () => {
  if (!$('qr-dialog').open) releaseQRCode();
});
for (const id of ['account-dialog', 'account-info-dialog']) {
  $(id).addEventListener('close', flushAccountsReload);
}
$('account-dialog').addEventListener('close', () => {
  if (!$('account-dialog').open && state.qr?.apply === fillScannedAccount) closeQRCode();
});
for (const event of ['pointerdown', 'focusin']) {
  document.addEventListener(event, (ev) => {
    if (activeSplitMenu && !activeSplitMenu.contains(ev.target)) closeSplitMenu();
  });
}
for (const split of document.querySelectorAll('.account-split')) {
  split.querySelector('.account-split-toggle').addEventListener('click', () => {
    if (activeSplitMenu === split) closeSplitMenu(true);
    else openSplitMenu(split);
  });
  split.addEventListener('keydown', (event) => {
    const direction = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!direction || split.querySelector('.account-split-toggle').disabled) return;
    event.preventDefault();
    if (activeSplitMenu !== split) {
      openSplitMenu(split, direction < 0 ? 'last' : 'first');
    } else {
      const items = [...split.querySelector('.account-split-menu').children];
      const index = items.indexOf(event.target);
      items[index < 0 ? (direction < 0 ? items.length - 1 : 0) : (index + direction + items.length) % items.length].focus();
    }
  });
}
window.addEventListener('resize', () => {
  closeSplitMenu();
  finishAccountDrag(false);
});
bind('account-search-toggle', () => {
  finishAccountDrag(false, false);
  const search = $('account-search');
  toggleAccountSearch(search.hidden || search.classList.contains('is-closing'));
  renderAccounts();
});
bind('account-search', (event) => {
  finishAccountDrag(false, false);
  state.accountSearch = event.currentTarget.value.trim();
  renderAccounts();
}, 'input');
bind('account-category', (event) => {
  finishAccountDrag(false, false);
  state.accountCategory = event.currentTarget.value;
  renderAccounts();
}, 'change');
bind('accounts-select-all', (event) => {
  const checked = event.currentTarget.checked;
  const entries = accountListEntries();
  state.selectedAccounts.clear();
  if (checked) {
    for (const { account } of entries) state.selectedAccounts.add(accountRowId(account));
  }
  for (const card of $('account-rows').querySelectorAll('.account-card')) {
    card.classList.toggle('is-selected', checked);
    const input = card.querySelector('.account-select');
    if (input) input.checked = checked;
  }
  updateAccountSelection(entries);
}, 'change');
bind('export-accounts-copy', () => copyAccounts(selectedAccounts()));
bind('account-export-clipboard', () => {
  closeSplitMenu(true);
  return copyAccounts(selectedAccounts());
});
bind('account-export-file', () => {
  closeSplitMenu(true);
  downloadAccounts();
});
bind('account-import-clipboard', importAccountsFromClipboard);
bind('account-import-file-trigger', () => {
  closeSplitMenu(true);
  $('account-import-file').click();
});
bind('account-import-file', importAccountsFromFile, 'change');
bind('account-import-text', () => {
  if (!accountImport) return;
  accountImport.request++;
  clearAccountImportPreview();
  accountImportMessage('');
}, 'input');
bind('account-import-parse', () => {
  if (!accountImport) return;
  return previewAccountImport(accountImport, $('account-import-text').value);
});
bind('account-import-check-conflicts', () => setAccountImportConflicts(true));
bind('account-import-uncheck-conflicts', () => setAccountImportConflicts(false));
bind('account-import-confirm', confirmAccountImport);
$('account-import-dialog').addEventListener('close', () => {
  if ($('account-import-dialog').open || !accountImport) return;
  clearAccountImportPreview();
  accountImport = null;
  $('account-import-text').value = '';
});
$('account-copy-fallback-dialog').addEventListener('close', () => {
  if (!$('account-copy-fallback-dialog').open) $('account-copy-fallback-text').value = '';
});
bind('refresh-accounts', () => {
  if (state.dirty && !confirm(t('discard_unapplied_changes_and_refresh'))) return;
  return discardAccountChanges();
});
bind('save-accounts', () => saveAccounts());
bind('accounts-apply-bar', () => saveAccounts());
bind('accounts-discard', discardAccountChanges);
for (const [id, key] of [
  ['account-sdk', 'sdk_type'],
  ['account-platform', 'platform_type'],
  ['account-model', 'model_type'],
])
  bind(
    id,
    () => {
      collectFields();
      state.draft[key] = $(id).value;
      const h = state.schema.hierarchy;
      if (key === 'sdk_type') state.draft.platform_type = Object.keys(h[state.draft.sdk_type])[0];
      if (key !== 'model_type')
        state.draft.model_type = h[state.draft.sdk_type][state.draft.platform_type][0];
      state.accountTypeCustom = true;
      syncHierarchy();
      renderAccountTypeLevels();
      renderAccountFields();
    },
    'change',
  );
for (const id of ['account-auto', 'account-server-type'])
  bind(
    id,
    () => {
      collectFields();
      state.accountTypeCustom = !presetFor(state.draft);
      renderAccountTypeLevels();
      renderAccountFields();
    },
    'change',
  );
$('account-form').addEventListener('submit', (ev) => {
  ev.preventDefault();
  try {
    collectFields();
    if (state.editing === null) state.accounts.push(clone(state.draft));
    else replaceAccount(state.editing, clone(state.draft));
    dirty();
    renderAccounts();
    $('account-dialog').close();
  } catch (error) {
    $('account-status').textContent = '';
    $('account-error').textContent = error.message;
  }
});
bind('qsign-add', () => {
  collectFields();
  const rows = (state.draft.extends['qsign-server'] ||= []);
  if (rows.length < 10) rows.push({ addr: '', key: '', _source_index: -1 });
  renderQsign();
});
bind(
  'qsign-protocol',
  () => {
    collectFields();
    renderQsign();
  },
  'change',
);
bind('notification-clear', clearNotifications);
bind('webhook-refresh', refreshWebhook);
bind('webhook-copy', copyWebhook);
bind('log-level-filter', async (ev) => {
  const button = ev.target.closest('[data-log-level]');
  if (!button) return;
  if (button.dataset.logLevel === 'all') {
    const all = selectedLogLevels().length === Object.keys(levels).length;
    document.querySelectorAll('#log-level-filter [data-log-level]:not([data-log-level="all"])')
      .forEach((levelButton) => levelButton.setAttribute('aria-pressed', String(!all)));
  } else {
    button.setAttribute('aria-pressed', String(button.getAttribute('aria-pressed') !== 'true'));
  }
  updateLogFilter();
  await openLogs();
}, 'click');
bind('log-view-switch', (ev) => {
  const button = ev.target.closest('[data-log-view]');
  if (button) setLogViewMode(button.dataset.logView);
}, 'click');
bind('log-message-mode', async (ev) => {
  const button = ev.target.closest('[data-log-format]');
  const group = ev.currentTarget;
  if (!button || button.disabled || button.dataset.logFormat === state.logMessageMode) return;
  const mode = button.dataset.logFormat;
  group.querySelectorAll('button').forEach((item) => { item.disabled = true; });
  try {
    const result = await api('/api/logs/display', { method: 'PUT', body: { format: mode } });
    state.logMessageMode = result.format;
    updateLogFormatControl();
    renderLogs();
  } catch (error) {
    updateLogFormatControl();
    throw error;
  } finally {
    group.querySelectorAll('button').forEach((item) => { item.disabled = false; });
  }
}, 'click');
bind('log-scroll', (ev) => {
  const button = ev.currentTarget;
  button.setAttribute('aria-pressed', String(button.getAttribute('aria-pressed') !== 'true'));
  renderLogs();
}, 'click');
updateLogFilter();
updateLogViewControl();
updateLogFormatControl();
updateTerminalViewControl();
updateNotificationBadge();
let lastAppliedThemeId = document.documentElement.dataset.themeId || '';
window.addEventListener('olivos:theme-applied', (event) => {
  const nextThemeId = event.detail?.themeId || document.documentElement.dataset.themeId || '';
  const themeSwitched = nextThemeId !== lastAppliedThemeId;
  lastAppliedThemeId = nextThemeId;
  if (state.page === 'themes') renderThemes({ measure: !themeSwitched });
  if (sidebarMotion && motionScale() === 0) stopSidebarMotion();
  if (themeSwitched) {
    window.requestAnimationFrame(() => syncAllSegmentedIndicators({ immediate: true }));
  }
});
bind('terminal-scroll', (ev) => {
  const button = ev.currentTarget;
  button.setAttribute('aria-pressed', String(button.getAttribute('aria-pressed') !== 'true'));
  renderTerminalLogs();
}, 'click');
bind('terminal-view-switch', (ev) => {
  const button = ev.target.closest('[data-terminal-view]');
  if (button) setTerminalViewMode(button.dataset.terminalView);
}, 'click');
bind('terminal-log-view-switch', (ev) => {
  const button = ev.target.closest('[data-terminal-view]');
  if (button) setTerminalViewMode(button.dataset.terminalView);
}, 'click');
bind('virtual-user', () => {
  if (state.terminalViewMode === 'bubbles') renderTerminalLogs();
}, 'input');
bind('terminal-picker', () => {
  setTerminalDrawerOpen($('terminal-picker').getAttribute('aria-expanded') !== 'true');
});
bind('terminal-drawer-close', () => setTerminalDrawerOpen(false));
bind('terminal-drawer-backdrop', () => setTerminalDrawerOpen(false));
document.addEventListener('keydown', (event) => {
  const drawer = $('terminal-drawer');
  if (!drawer || drawer.hidden) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    setTerminalDrawerOpen(false);
    return;
  }
  trapTerminalDrawerFocus(event);
});
bind('terminal-qr', () => showQRCode(state.selected));
bind(
  'terminal-form',
  (ev) => {
    ev.preventDefault();
    const socket = state.streams.get('terminal')?.socket;
    if (!socket || socket.readyState !== WebSocket.OPEN) throw new Error(t('the_terminal_is_not_connected_try_again_later'));
    const packet = { data: $('terminal-input').value };
    if (state.selected.model === 'virtual_terminal')
      packet.user_conf = {
        user_id: $('virtual-user').value,
        user_name: $('virtual-name').value,
        flag_group: $('virtual-type').value === 'group',
        target_id: $('virtual-group').value,
        group_role: 'member',
      };
    socket.send(JSON.stringify(packet));
    $('terminal-input').value = '';
  },
  'submit',
);
bind('toggle-path', () => {
  state.showPath = !state.showPath;
  renderPlugins();
});
bind('configure-plugins-by-account', () => openAccountPluginsDialog());
bind('plugin-accounts-search', (event) => {
  state.pluginAccountsDialog.search = event.target.value;
  renderPluginAccountsDialog();
}, 'input');
bind('plugin-accounts-show-all', () => {
  state.pluginAccountsDialog.showAll = !state.pluginAccountsDialog.showAll;
  renderPluginAccountsDialog();
});
bind('plugin-accounts-select-all', () => {
  const dlg = state.pluginAccountsDialog;
  for (const account of filteredPluginAccounts(dlg.showAll, dlg.search)) {
    dlg.draftDisabled.delete(account.hash);
  }
  renderPluginAccountsDialog();
});
bind('plugin-accounts-select-none', () => {
  const dlg = state.pluginAccountsDialog;
  for (const account of filteredPluginAccounts(dlg.showAll, dlg.search)) {
    dlg.draftDisabled.add(account.hash);
  }
  renderPluginAccountsDialog();
});
bind('plugin-accounts-refresh', async () => {
  const dlg = state.pluginAccountsDialog;
  const openGeneration = dlg.openGeneration;
  const authGeneration = state.authGeneration;
  const namespace = dlg.namespace;
  const sourcePage = state.page;
  const result = await loadPluginAccounts();
  if (
    openGeneration !== dlg.openGeneration ||
    authGeneration !== state.authGeneration ||
    !$('plugin-accounts-dialog').open ||
    dlg.namespace !== namespace
  ) {
    return;
  }
  if (!result || state.pluginAccountsError) {
    renderPluginAccountsDialog();
    return;
  }
  const latest = pluginDisabledAccountList(namespace);
  dlg.initialDisabled = new Set(latest);
  dlg.draftDisabled = new Set(latest);
  dlg.error = '';
  dlg.conflict = false;
  renderPluginAccountsDialog();
  notify(t('refreshed_plugin_switch_settings'), { kind: 'success', page: sourcePage });
});
bind('plugin-accounts-save', () => savePluginAccountsDialog());
bind('account-plugins-show-all', () => {
  state.accountPluginsDialog.showAll = !state.accountPluginsDialog.showAll;
  renderAccountPluginsDialog();
});
bind('account-plugins-search', (event) => {
  const dlg = state.accountPluginsDialog;
  dlg.search = event.target.value;
  const selectedAccount = visiblePluginAccounts(dlg.showAll).find((account) => account.hash === dlg.selectedHash) || null;
  const filteredPlugins = renderAccountPluginsList(selectedAccount);
  syncAccountPluginsDialogMeta(selectedAccount, filteredPlugins);
}, 'input');
bind('account-plugins-select-all', () => {
  const dlg = state.accountPluginsDialog;
  if (!dlg.selectedHash) return;
  for (const [namespace] of filteredPluginsForAccount(dlg.search)) {
    dlg.draftByPlugin.get(namespace)?.delete(dlg.selectedHash);
  }
  const selectedAccount = visiblePluginAccounts(dlg.showAll).find((account) => account.hash === dlg.selectedHash) || null;
  const filteredPlugins = renderAccountPluginsList(selectedAccount);
  syncAccountPluginsDialogMeta(selectedAccount, filteredPlugins);
});
bind('account-plugins-select-none', () => {
  const dlg = state.accountPluginsDialog;
  if (!dlg.selectedHash) return;
  for (const [namespace] of filteredPluginsForAccount(dlg.search)) {
    let target = dlg.draftByPlugin.get(namespace);
    if (!target) {
      target = new Set();
      dlg.draftByPlugin.set(namespace, target);
    }
    target.add(dlg.selectedHash);
  }
  const selectedAccount = visiblePluginAccounts(dlg.showAll).find((account) => account.hash === dlg.selectedHash) || null;
  const filteredPlugins = renderAccountPluginsList(selectedAccount);
  syncAccountPluginsDialogMeta(selectedAccount, filteredPlugins);
});
bind('account-plugins-refresh', async () => {
  const dlg = state.accountPluginsDialog;
  const openGeneration = dlg.openGeneration;
  const authGeneration = state.authGeneration;
  const sourcePage = state.page;
  const result = await loadPluginAccounts();
  if (
    openGeneration !== dlg.openGeneration ||
    authGeneration !== state.authGeneration ||
    !$('account-plugins-dialog').open
  ) {
    return;
  }
  if (!result || state.pluginAccountsError) {
    renderAccountPluginsDialog();
    return;
  }
  initAccountPluginsDraft();
  dlg.error = '';
  dlg.conflict = false;
  renderAccountPluginsDialog();
  notify(t('refreshed_plugin_switch_settings'), { kind: 'success', page: sourcePage });
});
bind('account-plugins-save', () => saveAccountPluginsDialog());
bind('open-plugin-folder', async () => {
  const sourcePage = state.page;
  const result = await api('/api/plugins/open', { method: 'POST' });
  notify(t('opened_the_plugin_directory_in_the_file_manager', { 0: result.path }), {
    kind: 'success',
    page: sourcePage,
  });
});
bind('plugin-schedule-timezone', () => renderScheduleSettings(), 'change');
bind('plugin-schedule-form', saveScheduleSettings, 'submit');
bind('tk-bridge-dialog', () => {
  if (!$('tk-bridge-dialog').open) finishTkPreview();
}, 'close');
function updateBackToTop() {
  const btn = $('back-to-top');
  const scroller = $('page-scroll');
  if (!btn || !scroller) return;
  const visible = state.page !== 'plugin-page' && scroller.scrollTop > 200;
  if (visible === !btn.hidden && !btn.classList.contains('is-closing')) return;
  if (visible) showWithMotion(btn, { durationMs: 200 });
  else hideWithMotion(btn, { durationMs: 140 });
}
if ($('page-scroll')) {
  $('page-scroll').addEventListener('scroll', updateBackToTop, { passive: true });
  window.addEventListener('resize', updateBackToTop);
}
if ($('back-to-top')) {
  bind('back-to-top', () => {
    const scroller = $('page-scroll');
    if (!scroller) return;
    scroller.scrollTo({
      top: 0,
      behavior: reducedMotionQuery.matches ? 'auto' : 'smooth',
    });
  });
}
window.addEventListener('blur', () => {
  clearSidebarSwipe();
  finishAccountDrag(false);
});
document.addEventListener('visibilitychange', () => {
  const qr = state.qr;
  if (document.hidden) {
    clearSidebarSwipe();
    finishAccountDrag(false);
    if (qr?.apply && qrIsOpen(qr)) qr.sawHidden = true;
    stopUptimeLoop();
    return;
  }
  if (qr?.apply) {
    qr.skipBeforeUnloadUntil = 0;
    if (qr.pendingCredentials && !qr.polling && qrIsOpen(qr)) {
      const pending = qr.pendingCredentials;
      qr.pendingCredentials = null;
      qr.sawHidden = false;
      finishQrBind(qr, pending);
    } else if (qr.path) {
      if (qr.polling && qr.sawHidden) {
        qr.repollOnSettle = true;
        qr.sawHidden = false;
      } else if (!qr.polling) {
        qr.sawHidden = false;
        pollQrBind(qr);
      }
    }
  }
  if (state.tkBridge?.id) refreshTkPreview(state.tkBridge);
  if (state.token && isStatusPage(state.page)) {
    if (state.page === 'dashboard') startUptimeLoop();
    refreshStatus().then(() => ensureSession()).catch(notifyError);
  }
});
for (const id of ['reload-plugins', 'dashboard-reload-plugins', 'plugin-files-reload']) {
  bind(id, async () => {
    if (confirm(t('reload_all_plugins'))) {
      await runAction('reload', '/api/plugins/reload', t('reloading_plugins'));
    }
  });
}
bind('check-update', () => requestUpdate('/api/update/check', 'POST', undefined, 'checking_for_updates'));
bind('update-stop', stopUpdate);
for (const button of $('update-channel-menu').children) {
  button.addEventListener('click', () => {
    const channel = button.dataset.updateChannel;
    closeSplitMenu(true);
    requestUpdate('/api/update/settings', 'PUT', { channel }, 'saving_the_update_channel_and_checking_for');
  });
}
$('update-dialog').addEventListener('close', () => {
  if (!$('update-dialog').open) state.updateOffer = null;
});
bind('update-install', () => {
  const offer = state.updateOffer;
  if (!offer || $('update-install').disabled) return;
  state.updateOffer = null;
  $('update-dialog').close();
  return requestUpdate('/api/update/install', 'POST', { candidate_id: offer.candidate_id }, 'requesting_update_installation', offer);
});
bind('dashboard-restart', async () => {
  if (isInstanceShuttingDown()) return;
  if (confirm(t('restart_olivos_all_accounts_and_plugins_will'))) {
    if (isInstanceShuttingDown()) return;
    await runAction('restart', '/api/restart', t('restarting_olivos'));
  }
});
bind('exit', async () => {
  if (isInstanceShuttingDown()) return;
  if (!confirm(t('stop_olivos_this_will_stop_all_accounts_and'))) return;
  if (isInstanceShuttingDown()) return;
  const pending = { authGeneration: state.authGeneration };
  state.actions.exit = pending;
  syncRestartButton();
  try {
    await api('/api/exit', { method: 'POST' });
    if (state.actions.exit !== pending || pending.authGeneration !== state.authGeneration) return;
    const updatePending = state.actions.update;
    if (updatePending?.offer) finishInstall(updatePending, 'the_update_was_cancelled_check_the_logs_for');
    notify(t('stopping_olivos'));
  } catch (error) {
    if (state.actions.exit === pending) {
      state.actions.exit = null;
      syncRestartButton();
    }
    throw error;
  }
});
window.addEventListener('beforeunload', (ev) => {
  const qr = state.qr;
  if (qr && Date.now() < (qr.skipBeforeUnloadUntil || 0)) return;
  if (state.dirty || (settingsIsDirty() && !state.settings?.redirecting)) {
    // 用户可以取消离开：此时不要销毁仍在编辑的绑定。
    ev.preventDefault();
    ev.returnValue = '';
  } else {
    // 未触发离开确认时尽早发送；Chromium 可能丢弃仅在 pagehide 发起的 keepalive。
    closeQRCode();
  }
});
window.addEventListener('pagehide', () => {
  const qr = state.qr;
  if (qr && Date.now() < (qr.skipBeforeUnloadUntil || 0)) return;
  const worker = navigator.serviceWorker?.controller;
  if (qr?.path && worker?.scriptURL === new URL('/service-worker.js', location.origin).href) {
    worker.postMessage({ type: 'olivos:cancel-qr-bind', path: qr.path, token: qr.token });
  }
  closeQRCode();
  revokeExportBlobUrls();
  for (const name of [...state.streams.keys()]) closeStream(name);
  clearInterval(state.timer);
  clearInterval(state.dashboardTimer);
  stopUptimeLoop();
});
window.addEventListener('pageshow', (ev) => {
  if (ev.persisted && state.token) login(null, state.token);
});
window.addEventListener('hashchange', () => {
  const ticket = takeLoginTicket();
  if (ticket !== null) {
    login(null, null, ticket);
  }
});
{
  initializeSidebar();
  initializeSelectMenus();
  syncPerformanceFactGrids();
  window.addEventListener('resize', schedulePerformanceFactGridSync);
  if (performanceFactColumnsQuery.addEventListener) {
    performanceFactColumnsQuery.addEventListener('change', schedulePerformanceFactGridSync);
  } else {
    performanceFactColumnsQuery.addListener(schedulePerformanceFactGridSync);
  }
  loadPublicVersion();
  if (document.readyState === 'complete') registerServiceWorker();
  else window.addEventListener('load', registerServiceWorker, { once: true });
  const toggle = $('plugin-navigation-toggle');
  const storageKey = 'olivos.webui.pluginsCollapsed';
  function setCollapsed(collapsed) {
    toggle.setAttribute('aria-expanded', String(!collapsed));
    $('plugin-links').hidden = collapsed;
  }
  try {
    setCollapsed(localStorage.getItem(storageKey) === 'true');
  } catch {
    // 禁用存储时仍可展开和收起。
  }
  toggle.addEventListener('click', () => {
    const collapsed = toggle.getAttribute('aria-expanded') === 'true';
    setCollapsed(collapsed);
    try {
      localStorage.setItem(storageKey, String(collapsed));
    } catch {
      // 折叠状态只在当前页面生效。
    }
  });
  const savedToken = cachedToken();
  if (startupTicket !== null) {
    login(null, null, startupTicket);
  } else if (savedToken?.startsWith('webui.')) {
    login(null, savedToken);
  } else if (savedToken) {
    // 旧版缓存的是长期 Token，升级后需要手动登录一次。
    resetLogin();
  } else {
    $('loading').hidden = true;
    $('login').hidden = false;
  }
}

function initOverlayScrollbars() {
  if (document.getElementById('overlay-scrollbars')) return;
  const layer = document.createElement('div');
  layer.id = 'overlay-scrollbars';
  layer.setAttribute('aria-hidden', 'true');
  document.body.append(layer);
  const entries = new Map();
  const hideDelay = 900;

  // 显式启用原生滚动条（scrollbar-width 不为 none）的元素会常驻原生条，悬浮层自动让位，
  // 避免同一容器同时出现原生与悬浮两根滚动条。
  function hasNativeScrollbar(target, style, axis) {
    const width = style.scrollbarWidth;
    if (width === 'none') return false;
    if (width === 'thin' || width === 'auto') return true;
    // 不支持 scrollbar-width 的浏览器：按盒模型差值判断原生滚动条是否占用空间。
    const border = axis === 'y'
      ? (parseFloat(style.borderLeftWidth) || 0) + (parseFloat(style.borderRightWidth) || 0)
      : (parseFloat(style.borderTopWidth) || 0) + (parseFloat(style.borderBottomWidth) || 0);
    const gutter = (axis === 'y'
      ? target.offsetWidth - target.clientWidth
      : target.offsetHeight - target.clientHeight) - border;
    return gutter > 0.5;
  }

  function dimensions(target) {
    const style = getComputedStyle(target);
    const y = !hasNativeScrollbar(target, style, 'y') &&
      /(auto|scroll|overlay)/.test(style.overflowY) &&
      target.scrollHeight > target.clientHeight + 1;
    const x = !hasNativeScrollbar(target, style, 'x') &&
      /(auto|scroll|overlay)/.test(style.overflowX) &&
      target.scrollWidth > target.clientWidth + 1;
    return { x, y };
  }

  function viewportBox(target) {
    const rect = target.getBoundingClientRect();
    return {
      left: Math.max(rect.left, 0),
      top: Math.max(rect.top, 0),
      right: Math.min(rect.right, window.innerWidth),
      bottom: Math.min(rect.bottom, window.innerHeight),
    };
  }

  function thumbFor(entry, axis) {
    if (!entry[axis]) {
      const thumb = document.createElement('div');
      thumb.className = 'overlay-scrollbar';
      thumb.dataset.axis = axis;
      layer.append(thumb);
      entry[axis] = thumb;
      bindDrag(entry, axis, thumb);
    }
    return entry[axis];
  }

  function positionEntry(entry, measured) {
    const target = entry.target;
    if (!target.isConnected) {
      window.clearTimeout(entry.timer);
      entry.y?.remove();
      entry.x?.remove();
      entries.delete(target);
      return false;
    }
    const dims = measured || dimensions(target);
    const view = viewportBox(target);
    const visible = view.right > view.left && view.bottom > view.top;
    const vertical = dims.y && visible;
    const horizontal = dims.x && visible;
    const thumbColor = getComputedStyle(target).getPropertyValue('--muted').trim();
    const height = view.bottom - view.top;
    const width = view.right - view.left;
    const sizeY = vertical ? Math.max(24, height * target.clientHeight / target.scrollHeight) : 0;
    const sizeX = horizontal ? Math.max(24, width * target.clientWidth / target.scrollWidth) : 0;
    const y = vertical ? target.scrollTop / (target.scrollHeight - target.clientHeight) : 0;
    const x = horizontal ? target.scrollLeft / (target.scrollWidth - target.clientWidth) : 0;
    const yThumb = thumbFor(entry, 'y');
    const xThumb = thumbFor(entry, 'x');
    for (const thumb of [yThumb, xThumb]) {
      if (thumbColor) thumb.style.setProperty('--overlay-scrollbar-color', thumbColor);
      else thumb.style.removeProperty('--overlay-scrollbar-color');
    }
    if (yThumb.hidden === vertical) yThumb.hidden = !vertical;
    if (xThumb.hidden === horizontal) xThumb.hidden = !horizontal;
    if (vertical) {
      yThumb.style.left = `${view.right - 9}px`;
      yThumb.style.top = `${view.top + y * (height - sizeY)}px`;
      yThumb.style.width = '6px';
      yThumb.style.height = `${sizeY}px`;
    }
    if (horizontal) {
      xThumb.style.left = `${view.left + x * (width - sizeX)}px`;
      xThumb.style.top = `${view.bottom - 9}px`;
      xThumb.style.width = `${sizeX}px`;
      xThumb.style.height = '6px';
    }
    return vertical || horizontal;
  }

  function show(target, { hover = false } = {}) {
    if (!(target instanceof Element)) return;
    if (target.closest('#sidebar') && (
      $('shell')?.classList.contains('sidebar-swiping') ||
      (sidebarIsMobile() ? !state.sidebarOpen : state.sidebarCollapsed)
    )) return;
    const dims = dimensions(target);
    if (!dims.x && !dims.y) {
      const existing = entries.get(target);
      if (existing) hideThumbs(existing);
      return;
    }
    let entry = entries.get(target);
    if (!entry) {
      entry = { target };
      entries.set(target, entry);
    }
    if (!positionEntry(entry, dims)) return;
    if (hover) entry.hovering = true;
    if (entry.y.dataset.visible !== 'true') entry.y.dataset.visible = 'true';
    if (entry.x.dataset.visible !== 'true') entry.x.dataset.visible = 'true';
    scheduleHide(entry);
  }

  function hideThumbs(entry) {
    if (entry.y) {
      entry.y.dataset.visible = 'false';
      entry.y.hidden = true;
    }
    if (entry.x) {
      entry.x.dataset.visible = 'false';
      entry.x.hidden = true;
    }
  }

  function scheduleHide(entry) {
    window.clearTimeout(entry.timer);
    entry.timer = window.setTimeout(() => {
      if (!entry.hovering) hideThumbs(entry);
    }, hideDelay);
  }

  function nearScrollbar(target, x, y) {
    if (!(target instanceof Element)) return false;
    const view = viewportBox(target);
    if (x < view.left || x > view.right || y < view.top || y > view.bottom) return false;
    if (view.right - x > 48 && view.bottom - y > 48) return false;
    const dims = dimensions(target);
    return (dims.y && view.right - x <= 48) || (dims.x && view.bottom - y <= 48);
  }

  let pointerFrame = 0;
  let pointerX = 0;
  let pointerY = 0;

  function handlePointerMove() {
    pointerFrame = 0;
    const hit = document.elementFromPoint(pointerX, pointerY);
    if (!hit || hit.closest('#overlay-scrollbars')) return;
    let near = null;
    for (let node = hit; node && node !== document.body; node = node.parentElement) {
      if (entries.has(node) && nearScrollbar(node, pointerX, pointerY)) {
        near = node;
        break;
      }
    }
    for (const entry of entries.values()) {
      if (entry.target === near) {
        show(near, { hover: true });
      } else if (entry.hovering) {
        entry.hovering = false;
        scheduleHide(entry);
      }
    }
  }

  function bindDrag(entry, axis, thumb) {
    thumb.addEventListener('pointerdown', (event) => {
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      event.preventDefault();
      const target = entry.target;
      const horizontal = axis === 'x';
      const view = viewportBox(target);
      const track = horizontal ? view.right - view.left : view.bottom - view.top;
      const thumbSize = horizontal ? thumb.offsetWidth : thumb.offsetHeight;
      const maxScroll = horizontal
        ? target.scrollWidth - target.clientWidth
        : target.scrollHeight - target.clientHeight;
      const start = horizontal ? event.clientX : event.clientY;
      const startScroll = horizontal ? target.scrollLeft : target.scrollTop;
      thumb.dataset.dragging = 'true';
      thumb.setPointerCapture?.(event.pointerId);
      const move = (moveEvent) => {
        const delta = (horizontal ? moveEvent.clientX : moveEvent.clientY) - start;
        const ratio = maxScroll / Math.max(1, track - thumbSize);
        if (horizontal) target.scrollLeft = startScroll + delta * ratio;
        else target.scrollTop = startScroll + delta * ratio;
        show(target);
      };
      const end = () => {
        thumb.dataset.dragging = 'false';
        thumb.removeEventListener('pointermove', move);
        thumb.removeEventListener('pointerup', end);
        thumb.removeEventListener('pointercancel', end);
        show(target);
      };
      thumb.addEventListener('pointermove', move);
      thumb.addEventListener('pointerup', end);
      thumb.addEventListener('pointercancel', end);
    });
  }

  document.addEventListener('scroll', (event) => {
    if (event.target instanceof Element) show(event.target);
  }, true);
  document.addEventListener('pointermove', (event) => {
    if (!entries.size || event.pointerType === 'touch' || sidebarSwipe || state.accountDragging) return;
    pointerX = event.clientX;
    pointerY = event.clientY;
    if (!pointerFrame) pointerFrame = window.requestAnimationFrame(handlePointerMove);
  }, { passive: true });
  window.addEventListener('resize', () => {
    for (const entry of [...entries.values()]) positionEntry(entry);
  });
  function hideEntry(entry) {
    window.clearTimeout(entry.timer);
    entry.hovering = false;
    for (const axis of ['x', 'y']) {
      if (entry[axis]) entry[axis].dataset.dragging = 'false';
    }
    hideThumbs(entry);
  }

  overlayScrollbarAPI = {
    hide(target) {
      for (const [node, entry] of entries.entries()) {
        if (node === target || (target instanceof Element && target.contains(node))) {
          hideEntry(entry);
        }
      }
    },
    refresh(target) {
      const entry = entries.get(target);
      if (entry) positionEntry(entry);
    },
  };
  document.addEventListener('close', (event) => {
    const dialog = event.target;
    if (dialog instanceof Element && dialog.tagName === 'DIALOG') {
      overlayScrollbarAPI?.hide(dialog);
    }
  }, true);
  for (const dialog of document.querySelectorAll('dialog')) {
    dialog.addEventListener('close', () => overlayScrollbarAPI?.hide(dialog));
  }
  for (const target of document.querySelectorAll('*')) {
    if (target.scrollTop > 0 || target.scrollLeft > 0) show(target);
  }
}
initOverlayScrollbars();

/* ==================== 设置中心（常用表单 + Raw JSON + 重启恢复） ==================== */
function settingsFriendlyKeyLabel(key) {
  const labelKey = settingsKeyLabelKeys[key];
  return labelKey ? `${t(labelKey)} (${key})` : key;
}

function cancelSettingsRawLiveValidate() {
  if (settingsRawLiveValidateTimer) {
    window.clearTimeout(settingsRawLiveValidateTimer);
    settingsRawLiveValidateTimer = 0;
  }
}

function scheduleSettingsRawLiveValidate(delayMs = 240) {
  cancelSettingsRawLiveValidate();
  settingsRawLiveValidateTimer = window.setTimeout(() => {
    settingsRawLiveValidateTimer = 0;
    const s = state.settings;
    const r = s?.raw;
    if (!r || s.mode !== 'raw' || !r.loaded || r.loading || r.saving) return;
    validateSettingsRaw({ live: true }).catch(() => {});
  }, delayMs);
}

function syncSettingsCollapsible(node, open, { immediate = false } = {}) {
  if (!node) return;
  const targetOpen = Boolean(open);
  const wasOpen = node.dataset.open === 'true';
  const ms = immediate || document.hidden ? 0 : motionMs(200);
  if (targetOpen) {
    const wasHidden = node.hidden;
    if (wasOpen && !wasHidden) return;
    cancelMotion(node);
    if (ms === 0) {
      node.hidden = false;
      node.dataset.open = 'true';
      return;
    }
    if (wasHidden) {
      node.dataset.open = 'false';
      node.hidden = false;
      void node.offsetHeight;
    }
    node.dataset.open = 'true';
    return;
  }
  if (!wasOpen && node.hidden) return;
  cancelMotion(node);
  if (ms === 0) {
    node.dataset.open = 'false';
    node.hidden = true;
    return;
  }
  node.dataset.open = 'false';
  const finish = () => {
    cancelMotion(node);
    if (node.dataset.open === 'false') {
      node.hidden = true;
    }
  };
  const onEnd = (event) => {
    if (event.target === node && event.propertyName === 'grid-template-rows') finish();
  };
  motionCleanupHandlers.set(node, onEnd);
  node.addEventListener('transitionend', onEnd);
  const timer = window.setTimeout(finish, ms + 48);
  motionTimers.set(node, timer);
}

function reconcileSettingsAnimatedList(container, entries, { animate = true } = {}) {
  if (!container) return;
  const ms = animate && !document.hidden ? motionMs(200) : 0;
  const existing = new Map();
  for (const child of Array.from(container.children)) {
    if (!child.classList?.contains('settings-live-row')) {
      child.remove();
      continue;
    }
    const key = child.dataset.rowKey;
    if (key && !existing.has(key)) existing.set(key, child);
    else child.remove();
  }

  const nextKeys = new Set();
  const ordered = [];
  for (const entry of entries) {
    nextKeys.add(entry.key);
    let row = existing.get(entry.key);
    if (row) {
      const wasLeaving = row.dataset.state === 'leaving';
      if (wasLeaving) {
        cancelMotion(row);
        row.dataset.state = 'open';
      }
      if (row.dataset.rowSig !== entry.signature) {
        row.dataset.rowSig = entry.signature;
        const inner = row.firstElementChild;
        if (inner) inner.replaceChildren(entry.build());
        if (ms > 0 && !wasLeaving) {
          restartMotionClass(row, 'is-updated', 200);
        }
      }
    } else {
      row = rawElement('div', null, {
        class: 'settings-live-row',
        'data-row-key': entry.key,
        'data-row-sig': entry.signature,
        'data-state': ms > 0 ? 'entering' : 'open',
      });
      const inner = rawElement('div', null, { class: 'settings-live-row-inner' });
      inner.append(entry.build());
      row.append(inner);
      row._needsEnter = ms > 0;
    }
    ordered.push(row);
  }

  // 移除不再存在的行：带退场动画时保留至收起结束再从 DOM 移除。
  for (const [key, row] of existing.entries()) {
    if (nextKeys.has(key)) continue;
    if (ms === 0) {
      cancelMotion(row);
      row.remove();
      continue;
    }
    if (row.dataset.state === 'leaving') continue;
    cancelMotion(row);
    row.classList.remove('is-updated');
    row.dataset.state = 'leaving';
    const finish = () => {
      cancelMotion(row);
      if (row.dataset.state === 'leaving') row.remove();
    };
    const onEnd = (event) => {
      if (event.target === row && event.propertyName === 'grid-template-rows') finish();
    };
    motionCleanupHandlers.set(row, onEnd);
    row.addEventListener('transitionend', onEnd);
    const timer = window.setTimeout(finish, ms + 48);
    motionTimers.set(row, timer);
  }

  // 仅在顺序变化或新插入时调整节点位置，避免打断正在运行的过渡动画。
  let anchor = container.firstElementChild;
  for (const row of ordered) {
    while (anchor && anchor.dataset.state === 'leaving') {
      anchor = anchor.nextElementSibling;
    }
    if (row !== anchor) {
      container.insertBefore(row, anchor || null);
    } else {
      anchor = anchor.nextElementSibling;
    }
  }

  const enteringRows = ordered.filter((row) => row._needsEnter);
  if (enteringRows.length) {
    void container.offsetHeight;
    for (const row of enteringRows) {
      delete row._needsEnter;
      if (row.dataset.state === 'entering') {
        row.dataset.state = 'open';
      }
    }
  }
}

function newSettingsState() {
  return {
    mode: 'form',
    loading: false,
    saving: false,
    restarting: false,
    redirecting: false,
    wizardInit: false,
    data: null,
    revision: '',
    error: null,
    conflict: false,
    conflictMessage: '',
    draft: {},
    resetKeys: new Set(),
    nonLoopbackAck: false,
    requestSeq: 0,
    raw: {
      loaded: false,
      loading: false,
      saving: false,
      validating: false,
      liveValidating: false,
      liveValidateFailed: false,
      revision: '',
      exists: true,
      path: '',
      parseError: null,
      hasSensitiveFields: false,
      savedText: '',
      text: '',
      validation: null,
      dirtySinceValidate: false,
      diffOpen: false,
      diffInit: false,
      diagInit: false,
      conflict: false,
      conflictMessage: '',
      requestSeq: 0,
      validateSeq: 0,
    },
  };
}

function resetSettingsState() {
  cancelSettingsRawLiveValidate();
  const keepRedirecting = Boolean(state.settings?.redirecting);
  state.settings = newSettingsState();
  state.settings.redirecting = keepRedirecting;
  clearTimeout(settingsAnnounceTimer);
  settingsAnnounceTimer = 0;
  syncSettingsCollapsible($('settings-wizard-collapse'), false, { immediate: true });
  syncSettingsCollapsible($('settings-raw-diff-collapse'), false, { immediate: true });
  if (settingsConfirmResolver) {
    const resolve = settingsConfirmResolver;
    settingsConfirmResolver = null;
    resolve(false);
  }
  syncSettingsDirtyBar();
  if ($('dashboard-restart')) syncRestartButton();
}

function settingsEqual(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((item, idx) => item === b[idx]);
  }
  return a === b;
}

function settingsFormatValue(value) {
  if (value === null || value === undefined || value === '') return t('settings_value_empty');
  if (Array.isArray(value)) return value.length ? `[${value.join(', ')}]` : '[]';
  return String(value);
}

function settingsFormatUrlHost(host) {
  const text = String(host || '').trim();
  if (text.includes(':') && !text.startsWith('[')) return `[${text}]`;
  return text;
}

function settingsIsValidIpv4(text) {
  const parts = text.split('.');
  if (parts.length !== 4) return false;
  return parts.every((part) => /^(?:0|[1-9]\d{0,2})$/.test(part) && Number(part) >= 0 && Number(part) <= 255);
}

function settingsIsValidIpv6(text) {
  if (!text.includes(':') || text.includes('[') || text.includes(']')) return false;
  try {
    const parsed = new URL(`http://[${text}]/`);
    return parsed.hostname.startsWith('[') && parsed.hostname.endsWith(']');
  } catch {
    return false;
  }
}

function settingsIsValidHost(raw) {
  if (typeof raw !== 'string') return false;
  const value = raw.trim();
  if (!value || /\s/.test(value) || value.includes('://')) return false;
  if (/[[\]/?#]/.test(value)) return false;
  if (settingsIsValidIpv4(value) || settingsIsValidIpv6(value)) return true;
  if (value.length > 253 || value.startsWith('.') || value.endsWith('.')) return false;
  const labels = value.split('.');
  if (!labels.every((label) => settingsHostnameLabelPattern.test(label))) return false;
  if (/^\d+$/.test(labels[labels.length - 1])) return false;
  return true;
}

function settingsNormalizeIpHost(raw) {
  let text = String(raw || '').trim().toLowerCase();
  if (text.startsWith('[') && text.endsWith(']')) text = text.slice(1, -1);
  if (text.startsWith('::ffff:')) {
    const mapped = text.slice(7);
    if (settingsIsValidIpv4(mapped)) return mapped;
  }
  return text;
}

function settingsIsLoopbackHost(host) {
  if (typeof host !== 'string') return false;
  const text = settingsNormalizeIpHost(host);
  if (text.replace(/\.+$/, '') === 'localhost' || text === '::1') return true;
  if (settingsIsValidIpv4(text)) return text.startsWith('127.');
  return false;
}

function settingsHostCovers(bindHost, viewerHost) {
  const bind = settingsNormalizeIpHost(bindHost);
  const viewer = settingsNormalizeIpHost(viewerHost);
  if (!bind || !viewer) return false;
  if (bind === viewer) return true;
  if (viewer.replace(/\.+$/, '') === 'localhost') return ['0.0.0.0', '127.0.0.1', '::1', '::'].includes(bind);
  const viewerIsV4 = settingsIsValidIpv4(viewer);
  const viewerIsV6 = settingsIsValidIpv6(viewer);
  if (!viewerIsV4 && !viewerIsV6) return bind === '0.0.0.0' || bind === '::';
  if (bind === '0.0.0.0') return viewerIsV4;
  if (bind === '::') return viewerIsV6;
  return bind === viewer;
}

function settingsDetectViewerContext(data = state.settings?.data) {
  const viewer = data?.viewer || {};
  const effectiveHost = String(data?.items?.['webui.host']?.effective ?? '127.0.0.1').trim() || '127.0.0.1';
  const rawEffectivePort = data?.items?.['webui.port']?.effective;
  const hasEffectivePort = rawEffectivePort !== null && rawEffectivePort !== undefined &&
    String(rawEffectivePort).trim() !== '';
  const effectivePort = hasEffectivePort ? Number(rawEffectivePort) : Number.NaN;
  const validEffectivePort = Number.isInteger(effectivePort) && effectivePort > 0 && effectivePort <= 65535;
  const urlPort = Number(location.port || (location.protocol === 'https:' ? 443 : 80));
  const browserHttps = location.protocol === 'https:';
  const browserHost = String(location.hostname || '').trim();
  const browserNonLoopback = Boolean(browserHost) && !settingsIsLoopbackHost(browserHost);
  const effectiveHostLoopback = settingsIsLoopbackHost(effectiveHost);
  const peerLoopback = Boolean(viewer.peer_loopback ?? viewer.loopback);
  const peerHost = String(viewer.peer_host || '').trim();
  const portMismatch = validEffectivePort && Number.isInteger(urlPort) && urlPort > 0 && urlPort !== effectivePort;
  const proxied = Boolean(
    viewer.proxied ||
    browserHttps ||
    (browserNonLoopback && (effectiveHostLoopback || peerLoopback)) ||
    portMismatch,
  );
  return {
    proxied,
    peerLoopback,
    peerHost,
    effectiveHost,
    effectivePort: validEffectivePort ? effectivePort : null,
    effectiveHostLoopback,
    origin: location.origin || `${location.protocol}//${location.host}`,
  };
}

function settingsWouldLoseCurrentAccess(viewerHost, oldHost, newHost, oldEnable = true, newEnable = true) {
  if (oldEnable && newEnable === false) return true;
  if (newEnable === false) return false;
  if (String(oldHost || '').trim().toLowerCase() === String(newHost || '').trim().toLowerCase()) return false;
  return !settingsHostCovers(newHost, viewerHost);
}

function settingsAnnounce(message) {
  const node = $('settings-live-announcer');
  if (!node) return;
  clearTimeout(settingsAnnounceTimer);
  node.textContent = '';
  if (!message) return;
  settingsAnnounceTimer = window.setTimeout(() => {
    node.textContent = message;
  }, 450);
}

function settingsLinkFieldError(input, errorId, shown) {
  if (!input || !errorId) return;
  const ids = (input.getAttribute('aria-describedby') || '').split(/\s+/).filter((id) => id && id !== errorId);
  if (shown) ids.push(errorId);
  if (ids.length) input.setAttribute('aria-describedby', ids.join(' '));
  else input.removeAttribute('aria-describedby');
}

function settingsSetFieldError(inputId, message, { announce = false } = {}) {
  const input = $(inputId);
  if (!input) return;
  const errorId = input.dataset.error;
  const errorEl = errorId ? $(errorId) : null;
  const hasError = Boolean(message);
  input.setAttribute('aria-invalid', String(hasError));
  input.classList.toggle('settings-is-invalid', hasError);
  if (errorEl) {
    errorEl.textContent = message || '';
    errorEl.hidden = !hasError;
  }
  settingsLinkFieldError(input, errorId, hasError);
  if (hasError && announce) {
    const label = input.labels?.[0]?.textContent?.trim();
    settingsAnnounce(label ? `${label}: ${message}` : message);
  }
}

function settingsClearAllFieldErrors() {
  const form = $('settings-form');
  if (!form) return;
  for (const el of form.querySelectorAll('[data-error]')) {
    settingsSetFieldError(el.id, '');
  }
}

async function settingsCopyText(text, successKey = 'settings_url_copied') {
  try {
    await navigator.clipboard.writeText(text);
    notify(t(successKey), { kind: 'success', page: state.page });
    return;
  } catch {
    // 回退到临时只读 textarea 复制。
  }
  const probe = document.createElement('textarea');
  probe.value = text;
  probe.setAttribute('readonly', '');
  probe.className = 'visually-hidden';
  document.body.append(probe);
  probe.select();
  let ok = false;
  try {
    ok = document.execCommand('copy');
  } catch {
    ok = false;
  }
  probe.remove();
  if (!ok) throw new Error(t('settings_copy_failed'));
  notify(t(successKey), { kind: 'success', page: state.page });
}

function settingsCurrentItemValue(key) {
  const s = state.settings;
  const item = s.data?.items?.[key];
  if (s.resetKeys.has(key)) {
    return clone(item && Object.hasOwn(item, 'base') ? item.base : (item?.default ?? null));
  }
  if (Object.hasOwn(s.draft, key)) return s.draft[key];
  return clone(item && Object.hasOwn(item, 'configured') ? item.configured : (item?.default ?? null));
}

function settingsFormChangesPayload() {
  const s = state.settings;
  const changes = {};
  const reset = [...s.resetKeys];
  if (!s.data?.items) return { changes, reset };
  for (const [key, item] of Object.entries(s.data.items)) {
    if (s.resetKeys.has(key)) continue;
    if (item.overridden_by) continue;
    if (!Object.hasOwn(s.draft, key)) continue;
    const draftVal = s.draft[key];
    const configuredVal = item.configured;
    if (!settingsEqual(draftVal, configuredVal)) {
      changes[key] = draftVal;
    }
  }
  return { changes, reset };
}

function settingsFormDirtyCount() {
  const { changes, reset } = settingsFormChangesPayload();
  return Object.keys(changes).length + reset.length;
}

function settingsRawIsDirty() {
  const r = state.settings?.raw;
  return Boolean(r?.loaded && r.text !== r.savedText);
}

function settingsIsDirty() {
  if (!state.settings) return false;
  return settingsFormDirtyCount() > 0 || settingsRawIsDirty();
}

function syncSettingsDirtyBar() {
  const bar = $('settings-dirty-bar');
  if (!bar) return;
  const s = state.settings;
  if (!s || state.page !== 'settings') {
    hideWithMotion(bar, { durationMs: 140 });
    return;
  }
  const textEl = $('settings-dirty-bar-text');
  const saveBtn = $('settings-save-bar');
  if (s.mode === 'raw') {
    const dirty = settingsRawIsDirty();
    if (textEl) textEl.textContent = dirty ? t('settings_raw_unsaved') : '';
    if (saveBtn) {
      saveBtn.disabled = s.raw.saving || Boolean(s.raw.validation && !s.raw.validation.ok && !s.raw.dirtySinceValidate);
      saveBtn.textContent = t('save');
    }
    if ($('settings-raw-discard-btn')) $('settings-raw-discard-btn').disabled = !dirty || s.raw.saving;
    if (dirty) showWithMotion(bar, { durationMs: 200 });
    else hideWithMotion(bar, { durationMs: 140 });
    return;
  }
  const count = settingsFormDirtyCount();
  const visible = count > 0 && !s.error;
  if (textEl) textEl.textContent = visible ? t('settings_unsaved_count', { 0: count }) : '';
  if (saveBtn) {
    saveBtn.disabled = s.saving || Boolean(s.error);
    saveBtn.textContent = t('settings_save_btn');
  }
  if (visible) showWithMotion(bar, { durationMs: 200 });
  else hideWithMotion(bar, { durationMs: 140 });
}

function initSettingsDraftFromData(data) {
  const s = state.settings;
  s.draft = {};
  s.resetKeys = new Set();
  s.nonLoopbackAck = false;
  for (const [key, item] of Object.entries(data?.items || {})) {
    s.draft[key] = clone(item.configured);
  }
}

function syncSettingsLanguageControl() {
  const sel = $('settings-browser-language');
  if (sel) sel.value = locale();
}

function syncSettingsRestartBanner() {
  const banner = $('settings-restart-banner');
  if (!banner) return;
  const s = state.settings;
  const items = s?.data?.items || {};
  const pendingKeys = Object.entries(items)
    .filter(([, meta]) => Boolean(meta?.pending_restart))
    .map(([key]) => key);
  const count = pendingKeys.length;
  banner.hidden = count === 0;
  if (count === 0) return;
  $('settings-restart-summary').textContent = t('settings_restart_summary', { 0: count });
  $('settings-restart-keys').textContent = pendingKeys.map(settingsFriendlyKeyLabel).join(' · ');
  const supported = Boolean(s.data?.restart?.supported);
  const ready = Boolean(state.instance?.ready ?? s.data?.restart?.ready);
  const phase = state.instance?.operation?.phase;
  const btn = $('settings-restart-btn');
  const unsupportedEl = $('settings-restart-unsupported');
  btn.hidden = !supported;
  unsupportedEl.hidden = supported;
  btn.disabled = !supported || !ready || isInstanceShuttingDown() ||
    Boolean(state.actions.update?.offer) || busyInstancePhases.includes(phase);
}

function renderSettingsFieldMeta(key) {
  const metaId = settingsFieldMetaIds[key];
  const host = metaId ? $(metaId) : null;
  const item = state.settings?.data?.items?.[key];
  if (!host || !item) return;
  host.replaceChildren();
  const isReset = state.settings.resetKeys.has(key);
  if (item.overridden_by) {
    host.append(rawElement('span', t('settings_badge_env_override', { 0: item.overridden_by }), {
      class: 'settings-status-badge settings-status-env',
    }));
  }
  if (item.pending_restart) {
    host.append(rawElement('span', t('settings_badge_pending_restart'), {
      class: 'settings-status-badge settings-status-pending',
    }));
  }
  if (isReset) {
    host.append(rawElement('span', t(item.base_is_custom ? 'settings_badge_will_reset_basic' : 'settings_badge_will_reset'), {
      class: 'settings-status-badge',
    }));
  }
  const hasDiff = !settingsEqual(item.effective, item.configured);
  const suppressAutoDiff = Boolean(item.auto_managed && !item.pending_restart && !item.overridden_by);
  if ((hasDiff && !suppressAutoDiff) || item.overridden_by) {
    host.append(rawElement('span', t('settings_meta_effective_configured', {
      0: settingsFormatValue(item.effective),
      1: settingsFormatValue(item.configured),
    }), { class: 'settings-field-diff mono' }));
  }
  const canReset = item.persisted !== null && item.persisted !== undefined && !item.overridden_by && !state.settings.error;
  if (canReset) {
    const resetBtn = rawElement('button', t(isReset ? 'settings_undo_reset' : 'reset_to_default'), {
      type: 'button',
      class: 'settings-reset-btn',
    });
    resetBtn.addEventListener('click', () => {
      if (state.settings.resetKeys.has(key)) {
        state.settings.resetKeys.delete(key);
      } else {
        state.settings.resetKeys.add(key);
        if (state.settings.data?.items?.[key]) {
          state.settings.draft[key] = clone(state.settings.data.items[key].configured);
        }
      }
      renderSettingsForm();
    });
    host.append(resetBtn);
  }
}

function renderSettingsUrlList(container, urls, { emptyKey = 'settings_wizard_no_lan_urls' } = {}) {
  if (!container) return;
  container.replaceChildren();
  if (!urls.length) {
    container.append(element('p', emptyKey, { class: 'hint' }));
    return;
  }
  for (const entry of urls) {
    const item = typeof entry === 'string' ? { url: entry, tagKey: '', tagClass: '' } : entry;
    const row = element('div', null, { class: 'settings-url-row' });
    if (item.tagKey) {
      const badgeClass = item.tagClass ? `settings-status-badge ${item.tagClass}` : 'settings-status-badge';
      row.append(rawElement('span', t(item.tagKey), { class: badgeClass }));
    }
    row.append(rawElement('code', item.url, { class: 'settings-url-code mono' }));
    const copyBtn = rawButton(t('copy_url'), () => settingsCopyText(item.url, 'settings_url_copied'));
    row.append(copyBtn);
    container.append(row);
  }
}

function renderSettingsWizardAndPreviews() {
  const s = state.settings;
  if (!s.data) return;
  const viewerCtx = settingsDetectViewerContext(s.data);
  const proxyBadge = $('settings-webui-proxy-badge');
  if (proxyBadge) {
    proxyBadge.hidden = !viewerCtx.proxied;
    proxyBadge.textContent = viewerCtx.proxied ? t('settings_badge_proxied') : '';
  }
  const proxyBanner = $('settings-proxy-banner');
  if (proxyBanner) {
    proxyBanner.hidden = !viewerCtx.proxied;
    if (viewerCtx.proxied) {
      $('settings-proxy-title').textContent = t('settings_proxy_banner_title', { 0: viewerCtx.origin });
      $('settings-proxy-desc').textContent = viewerCtx.effectiveHostLoopback
        ? t('settings_proxy_banner_loopback_desc', { 0: viewerCtx.effectiveHost })
        : t('settings_proxy_banner_non_loopback_desc', { 0: viewerCtx.effectiveHost });
    }
  }
  const host = String(settingsCurrentItemValue('webui.host') ?? '127.0.0.1').trim();
  const portVal = settingsCurrentItemValue('webui.port');
  const portNum = Number(portVal);
  const wizardCollapse = $('settings-wizard-collapse');
  const showWizard = Boolean(host) && !settingsIsLoopbackHost(host);
  if (showWizard) {
    const lanContainer = $('settings-lan-urls');
    const autoPort = Number.isInteger(portNum) && portNum === 0;
    if (autoPort) {
      lanContainer.replaceChildren(element('p', 'settings_wizard_auto_port_note', { class: 'hint' }));
    } else {
      const displayPort = Number.isInteger(portNum) && portNum >= 1 && portNum <= 65535
        ? portNum
        : (s.data.items?.['webui.port']?.effective ?? 20480);
      const entries = [];
      const seenUrls = new Set();
      const pushEntry = (addr, tagKey, tagClass) => {
        const clean = String(addr || '').trim();
        if (!clean) return;
        const url = `http://${settingsFormatUrlHost(clean)}:${displayPort}`;
        if (seenUrls.has(url)) return;
        seenUrls.add(url);
        entries.push({ url, tagKey, tagClass });
      };
      // 自定义非通配地址优先列出，便于用户直接复制自定义 IP/域名。
      if (host !== '0.0.0.0' && host !== '::' && settingsIsValidHost(host) && !settingsIsLoopbackHost(host)) {
        pushEntry(host, 'settings_url_tag_custom', 'settings-status-proxy');
      }
      const publicAddrs = Array.isArray(s.data.network?.public_addresses) ? s.data.network.public_addresses : [];
      if (publicAddrs.length) {
        for (const addr of publicAddrs) pushEntry(addr, 'settings_url_tag_public', 'settings-status-env');
      } else {
        pushEntry(t('settings_public_ip_placeholder'), 'settings_url_tag_public', 'settings-status-env');
      }
      const lanAddrs = Array.isArray(s.data.network?.lan_addresses)
        ? s.data.network.lan_addresses
        : (s.data.network?.addresses || []);
      for (const addr of lanAddrs) pushEntry(addr, 'settings_url_tag_lan', '');
      renderSettingsUrlList(lanContainer, entries);
    }
    $('settings-non-loopback-ack').checked = s.nonLoopbackAck;
  }
  syncSettingsCollapsible(wizardCollapse, showWizard, { immediate: !s.wizardInit });
  s.wizardInit = true;

  const onebotHost = String(settingsCurrentItemValue('onebot_post.host') ?? '127.0.0.1').trim() || '127.0.0.1';
  const onebotPort = settingsCurrentItemValue('onebot_post.port') ?? 55001;
  $('settings-preview-onebot-url').textContent = `http://${settingsFormatUrlHost(onebotHost)}:${onebotPort}/OlivOSMsgApi`;

  const webhookPreviewBase = String(s.data.server_previews?.qqguild_webhook_url || '');
  const webhookScheme = webhookPreviewBase.startsWith('https://') ? 'https' : 'http';
  const webhookHost = String(settingsCurrentItemValue('qqguild_webhook.host') ?? '0.0.0.0').trim() || '0.0.0.0';
  const webhookPort = settingsCurrentItemValue('qqguild_webhook.port') ?? 8080;
  let webhookPath = String(settingsCurrentItemValue('qqguild_webhook.xpath') ?? '/OlivOSQQGuildv2Webhook').trim() || '/OlivOSQQGuildv2Webhook';
  if (!webhookPath.startsWith('/')) webhookPath = `/${webhookPath}`;
  if (webhookPath.length > 1 && webhookPath.endsWith('/')) webhookPath = webhookPath.slice(0, -1);
  $('settings-preview-webhook-url').textContent = `${webhookScheme}://${settingsFormatUrlHost(webhookHost)}:${webhookPort}${webhookPath}/{AppID}`;
}

function renderSettingsRestartAtChips() {
  const host = $('settings-restart-at-chips');
  if (!host) return;
  host.replaceChildren();
  const list = Array.isArray(settingsCurrentItemValue('plugin.restart_at'))
    ? settingsCurrentItemValue('plugin.restart_at')
    : [];
  const disabled = Boolean(state.settings.error) || !settingsCurrentItemValue('plugin.enable_auto_restart');
  for (const timeStr of list) {
    const chip = rawElement('span', null, { class: 'settings-chip', role: 'listitem' });
    chip.append(rawElement('span', timeStr));
    const removeBtn = rawElement('button', '×', {
      type: 'button',
      class: 'settings-chip-remove',
      'aria-label': t('settings_remove_time', { 0: timeStr }),
    });
    removeBtn.disabled = disabled;
    removeBtn.addEventListener('click', () => {
      state.settings.resetKeys.delete('plugin.restart_at');
      const current = Array.isArray(state.settings.draft['plugin.restart_at'])
        ? [...state.settings.draft['plugin.restart_at']]
        : [];
      state.settings.draft['plugin.restart_at'] = current.filter((item) => item !== timeStr);
      renderSettingsForm();
    });
    chip.append(removeBtn);
    host.append(chip);
  }
}

function renderSettingsLoggerChecks() {
  const filterHost = $('settings-logger-filter-checks');
  const modeHost = $('settings-logger-mode-checks');
  if (!filterHost || !modeHost) return;
  const locked = Boolean(state.settings.error);
  const selectedLevels = new Set(Array.isArray(settingsCurrentItemValue('logger.fliter'))
    ? settingsCurrentItemValue('logger.fliter')
    : [2, 3, 4, 5]);
  filterHost.replaceChildren();
  for (const [lvl, label] of settingsLoggerLevels) {
    const wrap = rawElement('label', null, { class: 'settings-check-item' });
    const input = rawElement('input', null, { type: 'checkbox', value: String(lvl) });
    input.checked = selectedLevels.has(lvl);
    input.disabled = locked;
    input.addEventListener('change', () => {
      state.settings.resetKeys.delete('logger.fliter');
      const next = [];
      for (const box of filterHost.querySelectorAll('input[type="checkbox"]')) {
        if (box.checked) next.push(Number(box.value));
      }
      state.settings.draft['logger.fliter'] = next;
      syncSettingsDirtyBar();
    });
    wrap.append(input, rawElement('span', `${lvl} ${label}`, { class: 'mono' }));
    filterHost.append(wrap);
  }

  const selectedModes = new Set(Array.isArray(settingsCurrentItemValue('logger.mode'))
    ? settingsCurrentItemValue('logger.mode')
    : ['console_color', 'logfile', 'native', 'web']);
  modeHost.replaceChildren();
  for (const [mode, labelKey] of settingsLoggerModes) {
    const wrap = rawElement('label', null, { class: 'settings-check-item' });
    const input = rawElement('input', null, { type: 'checkbox', value: mode });
    input.checked = selectedModes.has(mode);
    input.disabled = locked;
    input.addEventListener('change', () => {
      state.settings.resetKeys.delete('logger.mode');
      const next = [];
      for (const box of modeHost.querySelectorAll('input[type="checkbox"]')) {
        if (box.checked) next.push(box.value);
      }
      state.settings.draft['logger.mode'] = next;
      $('settings-logger-web-warning').hidden = next.includes('web');
      syncSettingsDirtyBar();
    });
    wrap.append(input, element('span', labelKey));
    modeHost.append(wrap);
  }
  $('settings-logger-web-warning').hidden = selectedModes.has('web');
}

function renderSettingsIslands() {
  const grid = $('settings-islands-grid');
  if (!grid) return;
  const islands = [
    {
      title: 'settings_island_update_title',
      desc: 'settings_island_update_desc',
      file: 'conf/update.json',
      action: async () => {
        await navigate('dashboard');
        window.requestAnimationFrame(() => $('update-channel-toggle')?.focus());
      },
    },
    {
      title: 'settings_island_log_display_title',
      desc: 'settings_island_log_display_desc',
      file: 'conf/log_display.json',
      action: async () => {
        await navigate('logs');
        window.requestAnimationFrame(() => $('log-message-mode')?.querySelector('button')?.focus());
      },
    },
    {
      title: 'settings_island_schedule_title',
      desc: 'settings_island_schedule_desc',
      file: 'conf/plugin_schedule.json',
      action: async () => {
        await navigate('plugins');
        await switchPluginTab('loaded');
        setPluginOptionsOpen(true);
        window.requestAnimationFrame(() => $('plugin-schedule-timezone')?.focus());
      },
    },
    {
      title: 'settings_island_market_title',
      desc: 'settings_island_market_desc',
      file: 'conf/plugin_market.json',
      action: async () => {
        if (!state.opk.inventory?.files?.length) await loadOpkFiles().catch(() => null);
        await openMarketSettingsDialog();
      },
    },
    {
      title: 'settings_island_priority_title',
      desc: 'settings_island_priority_desc',
      file: 'conf/plugin_priority.json',
      action: async () => {
        await navigate('plugins');
        await switchPluginTab('loaded');
      },
    },
    {
      title: 'settings_island_accounts_title',
      desc: 'settings_island_accounts_desc',
      file: 'conf/plugin_accounts.json',
      action: async () => {
        await navigate('plugins');
        await switchPluginTab('loaded');
        window.requestAnimationFrame(() => $('configure-plugins-by-account')?.focus());
      },
    },
  ];
  grid.replaceChildren();
  for (const item of islands) {
    const card = element('article', null, { class: 'panel settings-island-card' });
    const head = element('div', null, { class: 'settings-island-head' });
    head.append(element('strong', item.title));
    card.append(head);
    card.append(element('p', item.desc, { class: 'settings-island-meta' }));
    const foot = element('div', null, { class: 'settings-inline-jump' });
    foot.append(rawElement('span', item.file, { class: 'hint mono' }));
    foot.append(button('settings_island_open', item.action));
    card.append(foot);
    grid.append(card);
  }
}

function renderSettingsForm() {
  const s = state.settings;
  const data = s.data;
  syncSettingsLanguageControl();
  if (!data) return;

  const locked = Boolean(s.error);
  $('settings-file-path').textContent = data.patch_path || 'conf/config.json';
  $('settings-corrupt-banner').hidden = !locked;
  if (locked) $('settings-corrupt-detail').textContent = s.error;
  $('settings-conflict-banner').hidden = !s.conflict;
  if (s.conflict) $('settings-conflict-detail').textContent = s.conflictMessage || t('settings_conflict_detail');

  // WebUI 主机单选模式
  const hostVal = String(settingsCurrentItemValue('webui.host') ?? '127.0.0.1');
  const hostOverridden = Boolean(data.items?.['webui.host']?.overridden_by);
  const hostMode = hostVal === '127.0.0.1' ? 'loopback' : hostVal === '0.0.0.0' ? 'all' : 'custom';
  for (const radio of document.querySelectorAll('input[name="settings-webui-host-mode"]')) {
    radio.checked = radio.value === hostMode;
    radio.disabled = locked || hostOverridden;
  }
  const customWrap = $('settings-webui-custom-host-wrap');
  const customInput = $('settings-webui-custom-host');
  customWrap.hidden = hostMode !== 'custom';
  if (document.activeElement !== customInput || customInput.value === '') {
    customInput.value = hostMode === 'custom' ? hostVal : (customInput.value || '::');
  }
  customInput.disabled = locked || hostOverridden;

  // 常规输入框与开关
  for (const [key, inputId] of Object.entries(settingsInputIds)) {
    const el = $(inputId);
    if (!el) continue;
    const val = settingsCurrentItemValue(key);
    const overridden = Boolean(data.items?.[key]?.overridden_by);
    if (el.type === 'checkbox') {
      el.checked = Boolean(val);
    } else if (key === 'system.language') {
      el.value = val ? String(val) : '';
    } else if (document.activeElement !== el || locked || overridden) {
      el.value = val === null || val === undefined ? '' : String(val);
    }
    el.disabled = locked || overridden;
  }

  // 插件自动重载总闸
  const autoRestart = Boolean(settingsCurrentItemValue('plugin.enable_auto_restart'));
  $('settings-plugin-disabled-note').hidden = autoRestart;
  $('settings-plugin-dependent').classList.toggle('is-disabled', !autoRestart);
  for (const id of ['settings-restart-at-input', 'settings-restart-at-add', 'settings-restart-interval', 'settings-plugin-restart-gate']) {
    const el = $(id);
    if (el) el.disabled = locked || !autoRestart;
  }
  renderSettingsRestartAtChips();
  renderSettingsLoggerChecks();
  renderSettingsWizardAndPreviews();

  for (const key of Object.keys(settingsFieldMetaIds)) {
    renderSettingsFieldMeta(key);
  }
  const onebotAutoNote = $('settings-onebot-auto-note');
  if (onebotAutoNote) {
    const postHostItem = data.items?.['onebot_post.host'];
    const postPortItem = data.items?.['onebot_post.port'];
    const showAutoNote = Boolean(postHostItem?.auto_managed && !postHostItem?.pending_restart);
    onebotAutoNote.hidden = !showAutoNote;
    if (showAutoNote) {
      onebotAutoNote.textContent = t('settings_onebot_auto_note', {
        0: postHostItem.effective ?? '0.0.0.0',
        1: postPortItem?.effective ?? 55001,
      });
    }
  }
  const webuiBadge = $('settings-webui-card-badge');
  const webuiPending = Boolean(data.items?.['webui.host']?.pending_restart || data.items?.['webui.port']?.pending_restart);
  webuiBadge.hidden = !webuiPending;
  webuiBadge.className = 'settings-status-badge settings-status-pending';
  webuiBadge.textContent = webuiPending ? t('settings_badge_pending_restart') : '';

  syncSettingsRestartBanner();
  renderSettingsIslands();
  syncSettingsDirtyBar();
  if ($('dashboard-restart')) syncRestartButton();
}

function renderSettingsRaw() {
  const r = state.settings.raw;
  $('settings-raw-repair-banner').hidden = !r.parseError;
  $('settings-raw-sensitive-banner').hidden = !r.hasSensitiveFields;
  $('settings-raw-conflict-banner').hidden = !r.conflict;
  if (r.conflict) $('settings-raw-conflict-detail').textContent = r.conflictMessage || t('settings_conflict_detail');
  const textarea = $('settings-raw-textarea');
  if (document.activeElement !== textarea || textarea.value !== r.text) {
    textarea.value = r.text;
  }
  textarea.disabled = r.loading || r.saving;
  const validation = r.validation;
  const errors = validation?.errors || [];
  const warnings = validation?.warnings || [];
  const dangerous = validation?.dangerous_changes || [];
  const hasKnownErrors = Boolean(validation && !validation.ok && !r.dirtySinceValidate);
  textarea.setAttribute('aria-invalid', String(hasKnownErrors));
  $('settings-raw-save-btn').disabled = r.loading || r.saving || hasKnownErrors;
  $('settings-raw-validate-btn').disabled = r.loading || r.saving || r.validating;
  $('settings-raw-format-btn').disabled = r.loading || r.saving;
  $('settings-raw-fill-btn').disabled = r.loading || r.saving || !validation?.can_fill_partial || !validation?.filled_text;
  $('settings-raw-diff-toggle').setAttribute('aria-expanded', String(r.diffOpen));
  const diffCollapse = $('settings-raw-diff-collapse');
  const diffWasOpen = diffCollapse?.dataset.open === 'true' && !diffCollapse.hidden;

  const diffList = $('settings-raw-diff-list');
  const diffs = validation?.changes_summary || [];
  const diffEntries = !diffs.length
    ? [{
      key: '__empty__',
      signature: t('settings_raw_diff_empty'),
      build: () => element('p', 'settings_raw_diff_empty', { class: 'hint' }),
    }]
    : diffs.map((diff, idx) => {
      const actionKey = diff.action === 'add' ? 'settings_raw_diff_add'
        : diff.action === 'remove' ? 'settings_raw_diff_remove' : 'settings_raw_diff_modify';
      const detail = diff.action === 'add'
        ? JSON.stringify(diff.new)
        : diff.action === 'remove'
          ? JSON.stringify(diff.old)
          : `${JSON.stringify(diff.old)} → ${JSON.stringify(diff.new)}`;
      const key = `${diff.path || '(root)'}#${idx}`;
      return {
        key,
        signature: `${diff.action}|${t(actionKey)}|${detail}`,
        build: () => {
          const row = element('div', null, { class: 'settings-diff-item' });
          row.append(rawElement('span', t(actionKey), { class: 'settings-status-badge' }));
          row.append(rawElement('strong', diff.path || '(root)'));
          row.append(rawElement('span', detail));
          return row;
        },
      };
    });
  reconcileSettingsAnimatedList(diffList, diffEntries, { animate: r.diffInit && diffWasOpen && r.diffOpen });
  syncSettingsCollapsible(diffCollapse, r.diffOpen, { immediate: !r.diffInit });
  r.diffInit = true;

  const statusEl = $('settings-raw-diag-status');
  if (r.dirtySinceValidate && !r.liveValidateFailed) {
    statusEl.textContent = t('settings_raw_diag_checking');
  } else if (r.dirtySinceValidate) {
    statusEl.textContent = t('settings_raw_diag_dirty');
  } else if (!validation) {
    statusEl.textContent = '';
  } else if (errors.length) {
    statusEl.textContent = t('settings_raw_diag_errors', { 0: errors.length });
  } else if (warnings.length || dangerous.length) {
    statusEl.textContent = t('settings_raw_diag_ok_warn', { 0: warnings.length + dangerous.length });
  } else {
    statusEl.textContent = t('settings_raw_diag_ok');
  }

  const animateDiag = r.diagInit;
  const errorEntries = errors.map((err, idx) => {
    const hasLoc = Number.isInteger(err.line) && err.line >= 1;
    const meta = [];
    if (err.path) meta.push(err.path);
    if (hasLoc) {
      meta.push(t('settings_raw_err_line_col', { 0: err.line, 1: err.column || 1 }) + ' ' + t('settings_raw_jump_hint'));
    }
    const locText = meta.join(' · ');
    const msgText = err.message || err.code || t('status_error');
    return {
      key: `err|${err.path || ''}|${err.code || ''}|${idx}`,
      signature: `${hasLoc ? 1 : 0}|${locText}|${msgText}`,
      build: () => {
        const item = element(hasLoc ? 'button' : 'div', null, {
          class: 'settings-diag-item settings-diag-error',
          ...(hasLoc ? { type: 'button' } : {}),
        });
        if (locText) item.append(rawElement('span', locText, { class: 'settings-diag-loc' }));
        item.append(rawElement('span', msgText));
        if (hasLoc) {
          item.addEventListener('click', () => settingsJumpRawEditor(err.line, err.column || 1));
        }
        return item;
      },
    };
  });
  reconcileSettingsAnimatedList($('settings-raw-errors-list'), errorEntries, { animate: animateDiag });

  const warningEntries = warnings.map((warn, idx) => {
    const msgText = warn.message || warn.code || 'Warning';
    return {
      key: `warn|${warn.path || ''}|${warn.code || ''}|${idx}`,
      signature: `${warn.path || ''}|${msgText}`,
      build: () => {
        const item = element('div', null, { class: 'settings-diag-item settings-diag-warning' });
        if (warn.path) item.append(rawElement('span', warn.path, { class: 'settings-diag-loc' }));
        item.append(rawElement('span', msgText));
        return item;
      },
    };
  });
  reconcileSettingsAnimatedList($('settings-raw-warnings-list'), warningEntries, { animate: animateDiag });

  const dangerousEntries = dangerous.map((itemData, idx) => {
    const titleText = `${t('settings_raw_dangerous_label')}: ${itemData.path || ''}`;
    const msgText = itemData.message || itemData.code || '';
    const recoveryText = itemData.recovery_hint ? t('settings_raw_recovery_hint', { 0: itemData.recovery_hint }) : '';
    return {
      key: `danger|${itemData.path || ''}|${itemData.code || ''}|${idx}`,
      signature: `${titleText}|${msgText}|${recoveryText}`,
      build: () => {
        const item = element('div', null, { class: 'settings-diag-item settings-diag-dangerous' });
        item.append(rawElement('strong', titleText));
        item.append(rawElement('span', msgText));
        if (recoveryText) {
          item.append(rawElement('code', recoveryText, { class: 'settings-diag-recovery' }));
        }
        return item;
      },
    };
  });
  reconcileSettingsAnimatedList($('settings-raw-dangerous-list'), dangerousEntries, { animate: animateDiag });
  r.diagInit = true;
  syncSettingsDirtyBar();
  if ($('dashboard-restart')) syncRestartButton();
}

function renderSettingsLocalizedUi() {
  if (state.settings.data) renderSettingsForm();
  if (state.settings.raw.loaded) renderSettingsRaw();
  syncSettingsRestartBanner();
}

function settingsJumpRawEditor(line, column = 1) {
  const textarea = $('settings-raw-textarea');
  if (!textarea) return;
  const text = textarea.value;
  let lineStart = 0;
  for (let i = 1; i < line; i++) {
    const nextNl = text.indexOf('\n', lineStart);
    if (nextNl === -1) {
      lineStart = text.length;
      break;
    }
    lineStart = nextNl + 1;
  }
  const offset = Math.min(text.length, lineStart + Math.max(0, column - 1));
  textarea.focus();
  textarea.setSelectionRange(offset, Math.min(text.length, offset + 1));
  const lineHeight = Number.parseFloat(getComputedStyle(textarea).lineHeight) || 20;
  textarea.scrollTop = Math.max(0, (line - 4) * lineHeight);
}

async function loadSettings({ preserveDraft = false } = {}) {
  const s = state.settings;
  const seq = ++s.requestSeq;
  const authGen = state.authGeneration;
  s.loading = true;
  $('settings-loading').hidden = false;
  try {
    const data = await api('/api/settings');
    if (seq !== s.requestSeq || authGen !== state.authGeneration) return null;
    s.data = data;
    s.revision = data.revision;
    s.error = data.error || null;
    s.conflict = false;
    s.conflictMessage = '';
    if (!preserveDraft) {
      initSettingsDraftFromData(data);
      settingsClearAllFieldErrors();
    }
    renderSettingsForm();
    return data;
  } finally {
    if (seq === s.requestSeq && authGen === state.authGeneration) {
      s.loading = false;
      $('settings-loading').hidden = true;
    }
  }
}

async function loadSettingsRaw() {
  cancelSettingsRawLiveValidate();
  const r = state.settings.raw;
  const seq = ++r.requestSeq;
  const authGen = state.authGeneration;
  r.validateSeq++;
  r.validating = false;
  r.liveValidating = false;
  r.liveValidateFailed = false;
  r.loading = true;
  renderSettingsRaw();
  try {
    const data = await api('/api/settings/raw');
    if (seq !== r.requestSeq || authGen !== state.authGeneration) return null;
    r.loaded = true;
    r.revision = data.revision;
    r.exists = Boolean(data.exists);
    r.path = data.path || '';
    r.parseError = data.parse_error || null;
    r.hasSensitiveFields = Boolean(data.has_sensitive_fields);
    r.savedText = data.text ?? '';
    r.text = r.savedText;
    r.validation = data.validation || null;
    r.dirtySinceValidate = false;
    r.conflict = false;
    r.conflictMessage = '';
    r.diagInit = false;
    renderSettingsRaw();
    return data;
  } finally {
    if (seq === r.requestSeq && authGen === state.authGeneration) {
      r.loading = false;
      renderSettingsRaw();
    }
  }
}

async function openSettingsPage() {
  syncSettingsLanguageControl();
  if (!state.settings.data || state.settings.conflict) {
    await loadSettings();
  } else {
    renderSettingsForm();
  }
  applySettingsModeUi(state.settings.mode, { immediate: true });
  if (state.settings.mode === 'raw' && !state.settings.raw.loaded) {
    await loadSettingsRaw();
  }
}

function applySettingsModeUi(mode, { immediate = false } = {}) {
  const prevMode = state.settings.mode;
  state.settings.mode = mode === 'raw' ? 'raw' : 'form';
  const changed = prevMode !== state.settings.mode;
  const formTab = $('settings-tab-form');
  const rawTab = $('settings-tab-raw');
  const formPane = $('settings-pane-form');
  const rawPane = $('settings-pane-raw');
  const isRaw = state.settings.mode === 'raw';
  if (!isRaw) cancelSettingsRawLiveValidate();
  formTab.classList.toggle('active', !isRaw);
  rawTab.classList.toggle('active', isRaw);
  formTab.setAttribute('aria-selected', String(!isRaw));
  rawTab.setAttribute('aria-selected', String(isRaw));
  formTab.tabIndex = isRaw ? -1 : 0;
  rawTab.tabIndex = isRaw ? 0 : -1;
  formPane.hidden = isRaw;
  rawPane.hidden = !isRaw;
  formPane.classList.remove('is-entering');
  rawPane.classList.remove('is-entering');
  if (!immediate && changed) {
    restartMotionClass(isRaw ? rawPane : formPane, 'is-entering', 200);
  }
  syncSegmentedIndicator($('settings-mode-switch'), { immediate });
  syncSettingsDirtyBar();
  if ($('dashboard-restart')) syncRestartButton();
}

async function switchSettingsMode(nextMode, { force = false } = {}) {
  const target = nextMode === 'raw' ? 'raw' : 'form';
  if (target === state.settings.mode) return false;
  const currentDirty = state.settings.mode === 'raw' ? settingsRawIsDirty() : settingsFormDirtyCount() > 0;
  if (!force && currentDirty) {
    if (!window.confirm(t('settings_discard_switch_confirm'))) return false;
    if (state.settings.mode === 'raw') {
      state.settings.raw.text = state.settings.raw.savedText;
      state.settings.raw.dirtySinceValidate = false;
    } else if (state.settings.data) {
      initSettingsDraftFromData(state.settings.data);
      settingsClearAllFieldErrors();
      renderSettingsForm();
    }
  }
  applySettingsModeUi(target);
  if (target === 'raw') {
    await loadSettingsRaw();
  } else {
    await loadSettings();
  }
  return true;
}

function settingsValidateField(key, { announce = false } = {}) {
  const val = settingsCurrentItemValue(key);
  let inputId = settingsInputIds[key] || '';
  let message = '';
  if (key === 'webui.host') {
    const radioMode = document.querySelector('input[name="settings-webui-host-mode"]:checked')?.value;
    if (radioMode !== 'custom') return '';
    inputId = 'settings-webui-custom-host';
    if (!settingsIsValidHost(String(val || ''))) message = t('settings_err_host_invalid');
  } else if (key === 'webui.port') {
    const num = Number(val);
    if (!Number.isInteger(num) || num < 0 || num > 65535 || String(val).trim() === '') {
      message = t('settings_err_port_range', { 0: 0, 1: 65535 });
    }
  } else if (key === 'onebot_post.host' || key === 'qqguild_webhook.host') {
    if (!settingsIsValidHost(String(val || ''))) message = t('settings_err_host_invalid');
  } else if (key === 'onebot_post.port' || key === 'qqguild_webhook.port') {
    const num = Number(val);
    if (!Number.isInteger(num) || num < 1 || num > 65535 || String(val).trim() === '') {
      message = t('settings_err_port_range', { 0: 1, 1: 65535 });
    }
  } else if (key === 'qqguild_webhook.xpath') {
    const text = String(val || '').trim();
    if (!text.startsWith('/') || /[\s?#]/.test(text)) message = t('settings_err_xpath_invalid');
  } else if (key === 'plugin.restart_interval_minutes') {
    const num = Number(val);
    if (String(val).trim() === '' || !Number.isFinite(num) || (num !== 0 && num < 6)) {
      message = t('settings_err_restart_interval');
    }
  } else if (key === 'system.name') {
    if (!String(val || '').trim()) message = t('settings_err_system_name');
  } else if (key === 'system.save_timeout') {
    const num = Number(val);
    if (String(val).trim() === '' || !Number.isFinite(num) || num <= 0) {
      message = t('settings_err_positive_number');
    }
  } else if (key === 'webui.buffer_limit') {
    const num = Number(val);
    if (!Number.isInteger(num) || num < 8 || num > 4096 || String(val).trim() === '') {
      message = t('settings_err_int_range', { 0: 8, 1: 4096 });
    }
  } else if (key === 'webui.plugin_page_cache') {
    const num = Number(val);
    if (!Number.isInteger(num) || num < 1 || num > 20 || String(val).trim() === '') {
      message = t('settings_err_int_range', { 0: 1, 1: 20 });
    }
  } else if (key === 'plugin.restart_gate') {
    const num = Number(val);
    if (!Number.isInteger(num) || num < 0 || String(val).trim() === '') {
      message = t('settings_err_non_negative_int');
    }
  }
  if (inputId) settingsSetFieldError(inputId, message, { announce });
  return message;
}

function settingsValidateAllFormFields() {
  const keys = [
    'webui.host',
    'webui.port',
    'onebot_post.host',
    'onebot_post.port',
    'qqguild_webhook.host',
    'qqguild_webhook.port',
    'qqguild_webhook.xpath',
    'plugin.restart_interval_minutes',
    'system.name',
    'system.save_timeout',
    'webui.buffer_limit',
    'webui.plugin_page_cache',
    'plugin.restart_gate',
  ];
  let firstInvalid = null;
  let invalidCount = 0;
  for (const key of keys) {
    if (state.settings.data?.items?.[key]?.overridden_by) continue;
    const msg = settingsValidateField(key);
    if (msg) {
      invalidCount++;
      if (!firstInvalid) {
        const inputId = key === 'webui.host' ? 'settings-webui-custom-host' : settingsInputIds[key];
        firstInvalid = $(inputId);
      }
    }
  }
  if (invalidCount > 0) {
    if (firstInvalid?.closest('details') && !firstInvalid.closest('details').open) {
      firstInvalid.closest('details').open = true;
    }
    firstInvalid?.focus();
    settingsAnnounce(t('settings_err_form_fix', { 0: invalidCount }));
    return false;
  }
  return true;
}

function settingsShowConfirmDialog({
  requires = [],
  warnings = [],
  dangerousChanges = [],
} = {}) {
  const dialog = $('settings-confirm-dialog');
  dialog.returnValue = '';
  if (settingsConfirmResolver) {
    const prev = settingsConfirmResolver;
    settingsConfirmResolver = null;
    prev(false);
  }
  const body = $('settings-confirm-body');
  const checks = $('settings-confirm-checks');
  const submitBtn = $('settings-confirm-submit');
  body.replaceChildren();
  checks.replaceChildren();

  if (dangerousChanges.length) {
    const box = element('div', null, { class: 'settings-confirm-box settings-confirm-box-danger' });
    box.append(element('strong', 'settings_confirm_section_dangerous'));
    for (const item of dangerousChanges) {
      box.append(rawElement('p', `${item.path ? item.path + ': ' : ''}${item.message || ''}`));
      if (item.recovery_hint) {
        box.append(rawElement('code', t('settings_raw_recovery_hint', { 0: item.recovery_hint }), {
          class: 'settings-diag-recovery',
        }));
      }
    }
    body.append(box);
  }
  if (requires.includes('confirm_non_loopback')) {
    const box = element('div', null, { class: 'settings-confirm-box settings-confirm-box-warning' });
    box.append(element('strong', 'settings_confirm_section_non_loopback'));
    box.append(element('p', 'settings_wizard_http_risk'));
    box.append(element('p', 'settings_wizard_firewall'));
    body.append(box);
  }
  if (requires.includes('confirm_remote_lockout')) {
    const box = element('div', null, { class: 'settings-confirm-box settings-confirm-box-danger' });
    box.append(element('strong', 'settings_confirm_section_lockout'));
    box.append(element('p', 'settings_confirm_lockout_desc'));
    body.append(box);
  }
  if (warnings.length) {
    const box = element('div', null, { class: 'settings-confirm-box settings-confirm-box-warning' });
    box.append(element('strong', 'settings_confirm_section_warnings'));
    for (const item of warnings) {
      box.append(rawElement('p', `${item.path ? item.path + ': ' : ''}${item.message || ''}`));
    }
    body.append(box);
  }

  const labelMap = {
    confirm_dangerous: 'settings_confirm_check_dangerous',
    confirm_non_loopback: 'settings_confirm_check_non_loopback',
    confirm_remote_lockout: 'settings_confirm_check_lockout',
    confirm_warnings: 'settings_confirm_check_warnings',
  };
  const boxes = [];
  for (const flag of requires) {
    const label = element('label', null, { class: 'settings-confirm-check' });
    const checkbox = rawElement('input', null, { type: 'checkbox', 'data-confirm-flag': flag });
    label.append(checkbox, element('span', labelMap[flag] || 'settings_confirm_check_warnings'));
    boxes.push(checkbox);
    checks.append(label);
  }
  const syncSubmit = () => {
    submitBtn.disabled = boxes.some((box) => !box.checked);
  };
  boxes.forEach((box) => box.addEventListener('change', syncSubmit));
  submitBtn.classList.toggle('danger', requires.includes('confirm_dangerous') || requires.includes('confirm_remote_lockout'));
  submitBtn.classList.toggle('primary', !submitBtn.classList.contains('danger'));
  syncSubmit();

  return new Promise((resolve) => {
    settingsConfirmResolver = resolve;
    openDialogSmooth(dialog);
  });
}

async function saveSettingsForm(ev) {
  ev?.preventDefault();
  const s = state.settings;
  if (!s.data || s.error || s.saving) return;
  if (!settingsValidateAllFormFields()) return;
  const { changes, reset } = settingsFormChangesPayload();
  if (!Object.keys(changes).length && !reset.length) return;

  const confirmFlags = {};
  s.saving = true;
  syncSettingsDirtyBar();
  try {
    if (Object.hasOwn(changes, 'webui.host')) {
      const oldHost = s.data.items?.['webui.host']?.configured || '127.0.0.1';
      const newHost = String(changes['webui.host']);
      if (!settingsIsLoopbackHost(newHost) && s.nonLoopbackAck) {
        confirmFlags.confirm_non_loopback = true;
      }
      const needsNonLoopback = !settingsIsLoopbackHost(newHost) && oldHost !== newHost && !confirmFlags.confirm_non_loopback;
      const viewerCtx = settingsDetectViewerContext();
      const accessHost = viewerCtx.proxied
        ? (viewerCtx.peerHost || (viewerCtx.peerLoopback ? '127.0.0.1' : location.hostname))
        : location.hostname;
      const needsLockout = settingsWouldLoseCurrentAccess(accessHost, oldHost, newHost, true, true);
      if (needsNonLoopback || needsLockout) {
        const preRequires = [];
        if (needsNonLoopback) preRequires.push('confirm_non_loopback');
        if (needsLockout) preRequires.push('confirm_remote_lockout');
        const ok = await settingsShowConfirmDialog({ requires: preRequires });
        if (!ok) return;
        for (const flag of preRequires) confirmFlags[flag] = true;
      }
    }

    let result = null;
    while (!result) {
      try {
        result = await api('/api/settings', {
          method: 'PUT',
          body: { revision: s.revision, changes, reset, ...confirmFlags },
        });
      } catch (error) {
        if (error.status === 409) {
          s.conflict = true;
          s.conflictMessage = error.message || t('settings_conflict_detail');
          renderSettingsForm();
          return;
        }
        const requires = error.data?.requires_confirm;
        if (error.status === 400 && Array.isArray(requires) && requires.length) {
          const ok = await settingsShowConfirmDialog({
            requires,
            warnings: error.data.warnings || [],
            dangerousChanges: error.data.dangerous_changes || [],
          });
          if (!ok) return;
          for (const flag of requires) confirmFlags[flag] = true;
          continue;
        }
        if (error.status === 400 && Array.isArray(error.data?.errors) && error.data.errors.length) {
          settingsAnnounce(error.data.errors[0].message || error.message);
        }
        throw error;
      }
    }
    s.revision = result.revision;
    s.conflict = false;
    s.conflictMessage = '';
    s.data.items = result.items;
    s.data.warnings = result.warnings || [];
    s.data.has_sensitive_fields = Boolean(result.has_sensitive_fields);
    s.data.server_previews = result.server_previews || s.data.server_previews;
    s.data.restart_redirect = result.restart_redirect || s.data.restart_redirect;
    initSettingsDraftFromData(s.data);
    settingsClearAllFieldErrors();
    renderSettingsForm();
    notify(t(result.restart_required ? 'settings_saved_restart_hint' : 'settings_saved_ok'), {
      kind: 'success',
      page: 'settings',
    });
  } finally {
    s.saving = false;
    syncSettingsDirtyBar();
  }
}

function discardSettingsForm() {
  if (!state.settings.data) return;
  initSettingsDraftFromData(state.settings.data);
  settingsClearAllFieldErrors();
  renderSettingsForm();
}

async function validateSettingsRaw({ live = false } = {}) {
  cancelSettingsRawLiveValidate();
  const r = state.settings.raw;
  const seq = ++r.validateSeq;
  const authGen = state.authGeneration;
  const textSnapshot = $('settings-raw-textarea').value;
  r.text = textSnapshot;
  r.liveValidateFailed = false;
  if (live) {
    r.liveValidating = true;
  } else {
    r.validating = true;
    renderSettingsRaw();
  }
  try {
    const result = await api('/api/settings/raw/validate', {
      method: 'POST',
      body: { text: textSnapshot },
    });
    if (seq !== r.validateSeq || authGen !== state.authGeneration || r.text !== textSnapshot) return null;
    r.validation = result;
    r.hasSensitiveFields = Boolean(result.has_sensitive_fields);
    r.dirtySinceValidate = false;
    r.liveValidateFailed = false;
    renderSettingsRaw();
    if (!live) {
      if (result.errors?.length) settingsAnnounce(t('settings_raw_diag_errors', { 0: result.errors.length }));
      else settingsAnnounce(t('settings_raw_diag_ok'));
    }
    return result;
  } catch (error) {
    if (live) {
      if (seq === r.validateSeq && authGen === state.authGeneration) {
        r.liveValidateFailed = true;
        renderSettingsRaw();
      }
      return null;
    }
    throw error;
  } finally {
    if (seq === r.validateSeq && authGen === state.authGeneration) {
      r.validating = false;
      r.liveValidating = false;
      if (!live) renderSettingsRaw();
    }
  }
}

async function formatSettingsRaw() {
  const textarea = $('settings-raw-textarea');
  const r = state.settings.raw;
  if (r.loading || r.saving) return;
  const result = await validateSettingsRaw();
  if (!result) return;
  if (result.formatted_text != null) {
    r.text = result.formatted_text;
    textarea.value = result.formatted_text;
    renderSettingsRaw();
    notify(t('settings_raw_formatted'), { kind: 'success', page: 'settings' });
  } else {
    const firstErr = result.errors?.[0]?.message || t('settings_raw_diag_errors', { 0: result.errors?.length || 1 });
    notify(t('settings_raw_format_failed', { 0: firstErr }), { kind: 'error', page: 'settings' });
  }
}

function fillPartialSettingsRaw() {
  const r = state.settings.raw;
  if (!r.validation?.can_fill_partial || !r.validation.filled_text) return;
  cancelSettingsRawLiveValidate();
  r.validateSeq++;
  r.validating = false;
  r.text = r.validation.filled_text;
  $('settings-raw-textarea').value = r.text;
  r.dirtySinceValidate = true;
  r.liveValidateFailed = false;
  renderSettingsRaw();
  notify(t('settings_raw_filled'), { kind: 'success', page: 'settings' });
  validateSettingsRaw({ live: true }).catch(() => {});
}

function discardSettingsRaw() {
  cancelSettingsRawLiveValidate();
  const r = state.settings.raw;
  r.validateSeq++;
  r.validating = false;
  r.text = r.savedText;
  r.validation = null;
  r.dirtySinceValidate = false;
  r.liveValidateFailed = false;
  renderSettingsRaw();
  validateSettingsRaw({ live: true }).catch(() => {});
}

async function saveSettingsRaw() {
  cancelSettingsRawLiveValidate();
  const r = state.settings.raw;
  if (r.saving) return;
  const authGen = state.authGeneration;
  r.text = $('settings-raw-textarea').value;
  const confirmFlags = {};
  r.validateSeq++;
  r.validating = false;
  r.liveValidating = false;
  r.saving = true;
  renderSettingsRaw();
  try {
    let result = null;
    while (!result) {
      try {
        result = await api('/api/settings/raw', {
          method: 'PUT',
          body: { revision: r.revision, text: r.text, ...confirmFlags },
        });
        if (authGen !== state.authGeneration) return;
      } catch (error) {
        if (authGen !== state.authGeneration) return;
        if (error.status === 409) {
          r.conflict = true;
          r.conflictMessage = error.message || t('settings_conflict_detail');
          renderSettingsRaw();
          return;
        }
        const requires = error.data?.requires_confirm;
        if (error.status === 400 && Array.isArray(requires) && requires.length) {
          const ok = await settingsShowConfirmDialog({
            requires,
            warnings: error.data.warnings || [],
            dangerousChanges: error.data.dangerous_changes || [],
          });
          if (authGen !== state.authGeneration || !ok) return;
          for (const flag of requires) confirmFlags[flag] = true;
          continue;
        }
        if (error.status === 400 && error.data) {
          r.validation = {
            ...(r.validation || {}),
            ok: false,
            errors: error.data.errors || [],
            warnings: error.data.warnings || [],
            dangerous_changes: error.data.dangerous_changes || [],
          };
          r.dirtySinceValidate = false;
          renderSettingsRaw();
          if (error.data.errors?.length) {
            settingsAnnounce(error.data.errors[0].message || error.message);
          }
          return;
        }
        throw error;
      }
    }
    r.revision = result.revision;
    r.savedText = r.text;
    r.parseError = null;
    r.conflict = false;
    r.conflictMessage = '';
    r.hasSensitiveFields = Boolean(result.has_sensitive_fields);
    r.dirtySinceValidate = false;
    r.validation = {
      ok: true,
      errors: [],
      warnings: result.warnings || [],
      dangerous_changes: [],
      can_fill_partial: false,
      filled_text: null,
      changes_summary: [],
    };
    renderSettingsRaw();
    await loadSettings();
    if (authGen !== state.authGeneration) return;
    notify(t(result.restart_required ? 'settings_saved_restart_hint' : 'settings_saved_ok'), {
      kind: 'success',
      page: 'settings',
    });
  } finally {
    if (authGen === state.authGeneration) {
      r.saving = false;
      renderSettingsRaw();
    }
  }
}

function stopSettingsRedirectCountdown() {
  clearInterval(settingsRedirectTimer);
  settingsRedirectTimer = 0;
  settingsRedirectDeadline = 0;
  if (state.settings) state.settings.redirecting = false;
}

function showSettingsRestartModalState({
  desc = '',
  url = '',
  lanUrls = [],
  command = '',
  hint = '',
  showCountdown = false,
} = {}) {
  const dialog = $('settings-restart-dialog');
  $('settings-restart-desc').textContent = desc;
  const urlWrap = $('settings-restart-url-wrap');
  urlWrap.hidden = !url;
  if (url) {
    settingsRestartTargetUrl = url;
    const link = $('settings-restart-url-link');
    link.href = url;
    link.textContent = url;
  }
  const lanWrap = $('settings-restart-lan-wrap');
  lanWrap.hidden = !lanUrls.length;
  if (lanUrls.length) renderSettingsUrlList($('settings-restart-lan-urls'), lanUrls);
  const cmdWrap = $('settings-restart-cmd-wrap');
  cmdWrap.hidden = !command;
  if (command) $('settings-restart-cmd-text').textContent = command;
  const hintEl = $('settings-restart-hint');
  hintEl.hidden = !hint;
  hintEl.textContent = hint;
  $('settings-restart-countdown-wrap').hidden = !showCountdown;
  openDialogSmooth(dialog);
}

function startSettingsRedirectCountdown(targetUrl) {
  stopSettingsRedirectCountdown();
  state.settings.redirecting = true;
  settingsRedirectDeadline = Date.now() + 5000;
  const update = () => {
    const remaining = Math.max(0, Math.ceil((settingsRedirectDeadline - Date.now()) / 1000));
    $('settings-restart-countdown-text').textContent = t('settings_restart_redirect_countdown', { 0: remaining });
    if (remaining <= 0) {
      stopSettingsRedirectCountdown();
      state.settings.redirecting = true;
      window.location.assign(targetUrl);
    }
  };
  update();
  settingsRedirectTimer = window.setInterval(update, 250);
}

async function triggerSettingsRestart() {
  if (isInstanceShuttingDown()) return;
  const authGen = state.authGeneration;
  state.settings.restarting = true;
  syncRestartButton();
  let fresh = null;
  try {
    fresh = await api('/api/settings');
    if (authGen !== state.authGeneration || !state.settings.restarting) return;
    state.settings.data = fresh;
    state.settings.revision = fresh.revision;
  } catch (error) {
    if (authGen === state.authGeneration) {
      state.settings.restarting = false;
      syncRestartButton();
    }
    notifyError(error);
    return;
  }
  if (!fresh.restart?.supported) {
    state.settings.restarting = false;
    syncRestartButton();
    return;
  }
  const redirect = { ...(fresh.restart_redirect || { mode: 'same' }) };
  const viewerCtx = settingsDetectViewerContext(fresh);
  if (redirect.mode === 'redirect' && viewerCtx.proxied) {
    redirect.mode = 'proxied';
  }
  if (redirect.mode === 'same') {
    state.settings.restarting = false;
    if (isInstanceShuttingDown()) {
      syncRestartButton();
      return;
    }
    if (Array.isArray(redirect.lan_urls) && redirect.lan_urls.length) {
      showSettingsRestartModalState({
        desc: t('settings_restart_lan_desc'),
        lanUrls: redirect.lan_urls,
        hint: t('settings_wizard_firewall'),
      });
    }
    await runAction('restart', '/api/restart', t('settings_restart_starting'));
    return;
  }

  const prevInstanceId = state.instance?.instance_id || null;
  let restartMeta = null;
  showSettingsRestartModalState({ desc: t('settings_restart_waiting') });
  try {
    restartMeta = await api('/api/restart', { method: 'POST' });
    if (authGen !== state.authGeneration) return;
  } catch (error) {
    if (authGen === state.authGeneration) {
      state.settings.restarting = false;
      syncRestartButton();
      closeDialogSmooth($('settings-restart-dialog'), { immediate: true });
    }
    throw error;
  }

  const maxWaitMs = Math.max(15000, ((restartMeta?.save_timeout || 120) + 15) * 1000);
  const deadline = performance.now() + maxWaitMs;
  let disconnected = false;
  while (performance.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 600));
    if (authGen !== state.authGeneration) return;
    try {
      const health = await readInstanceHealth();
      if (authGen !== state.authGeneration) return;
      if (!health || (prevInstanceId && health.instance_id && health.instance_id !== prevInstanceId)) {
        disconnected = true;
        break;
      }
    } catch {
      disconnected = true;
      break;
    }
  }
  if (authGen !== state.authGeneration) return;
  if (!disconnected) {
    state.settings.restarting = false;
    syncRestartButton();
    showSettingsRestartModalState({ desc: t('settings_restart_disconnect_timeout') });
    return;
  }

  if (redirect.mode === 'redirect') {
    const targetUrl = `${location.protocol}//${settingsFormatUrlHost(location.hostname)}:${redirect.port}`;
    const msg = t('settings_restart_redirect_desc');
    resetLogin(msg, 'info');
    showSettingsRestartModalState({
      desc: msg,
      url: targetUrl,
      hint: t('settings_restart_port_shift_hint'),
      showCountdown: true,
    });
    startSettingsRedirectCountdown(targetUrl);
  } else if (redirect.mode === 'auto_port') {
    const msg = t('settings_restart_auto_port_desc');
    resetLogin(msg, 'info');
    showSettingsRestartModalState({ desc: msg });
  } else if (redirect.mode === 'proxied') {
    const msg = t('settings_restart_proxied_desc', { 0: redirect.port });
    resetLogin(msg, 'info');
    showSettingsRestartModalState({ desc: msg });
  } else if (redirect.mode === 'disabled') {
    const cmd = redirect.recovery_hint || 'python main.py --config-set models.OlivOS_webUI.enable=true';
    const msg = t('settings_restart_disabled_desc');
    resetLogin(`${msg} ${cmd}`, 'info');
    showSettingsRestartModalState({ desc: msg, command: cmd });
  }
}

function addSettingsRestartAtTime() {
  const input = $('settings-restart-at-input');
  const raw = input.value.trim();
  if (!settingsTimePattern.test(raw)) {
    settingsSetFieldError(input.id, t('settings_err_time_format'), { announce: true });
    input.focus();
    return;
  }
  const current = Array.isArray(settingsCurrentItemValue('plugin.restart_at'))
    ? [...settingsCurrentItemValue('plugin.restart_at')]
    : [];
  if (current.includes(raw)) {
    settingsSetFieldError(input.id, t('settings_err_time_duplicate'), { announce: true });
    input.focus();
    return;
  }
  settingsSetFieldError(input.id, '');
  state.settings.resetKeys.delete('plugin.restart_at');
  current.push(raw);
  current.sort();
  state.settings.draft['plugin.restart_at'] = current;
  input.value = '';
  renderSettingsForm();
  input.focus();
}

function bindSettingsEvents() {
  if (!$('settings')) return;
  const tabButtons = [$('settings-tab-form'), $('settings-tab-raw')];
  for (const btn of tabButtons) {
    btn.addEventListener('click', () => {
      switchSettingsMode(btn.dataset.settingsMode).catch(notifyError);
    });
    btn.addEventListener('keydown', (event) => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const idx = tabButtons.indexOf(btn);
      let nextIdx = idx;
      if (event.key === 'ArrowRight') nextIdx = (idx + 1) % tabButtons.length;
      else if (event.key === 'ArrowLeft') nextIdx = (idx + tabButtons.length - 1) % tabButtons.length;
      else if (event.key === 'Home') nextIdx = 0;
      else if (event.key === 'End') nextIdx = tabButtons.length - 1;
      const target = tabButtons[nextIdx];
      switchSettingsMode(target.dataset.settingsMode)
        .then((switched) => {
          if (switched) target.focus();
        })
        .catch(notifyError);
    });
  }

  bind('settings-refresh-btn', async () => {
    if (state.settings.mode === 'raw') await loadSettingsRaw();
    else await loadSettings();
  });
  bind('settings-goto-raw-repair', () => switchSettingsMode('raw', { force: true }));
  bind('settings-reload-conflict', () => loadSettings());
  bind('settings-raw-reload-conflict', () => loadSettingsRaw());
  bind('settings-restart-btn', triggerSettingsRestart);
  bind('settings-goto-accounts-btn', () => navigate('accounts'));
  bind('settings-copy-onebot-url', () => settingsCopyText($('settings-preview-onebot-url').textContent, 'settings_url_copied'));
  bind('settings-copy-webhook-url', () => settingsCopyText($('settings-preview-webhook-url').textContent, 'settings_url_copied'));
  bind('settings-restart-url-copy', () => settingsCopyText(settingsRestartTargetUrl || $('settings-restart-url-link').href, 'settings_url_copied'));
  bind('settings-restart-cmd-copy', () => settingsCopyText($('settings-restart-cmd-text').textContent, 'settings_cmd_copied'));
  bind('settings-restart-cancel-redirect', () => {
    stopSettingsRedirectCountdown();
    $('settings-restart-countdown-wrap').hidden = true;
    $('settings-restart-hint').textContent = t('settings_restart_redirect_cancelled');
    $('settings-restart-hint').hidden = false;
  });

  bind('settings-browser-language', (ev) => {
    window.OlivOSI18N?.setLanguage(ev.target.value);
  }, 'change');

  for (const radio of document.querySelectorAll('input[name="settings-webui-host-mode"]')) {
    radio.addEventListener('change', () => {
      if (!radio.checked) return;
      state.settings.resetKeys.delete('webui.host');
      if (radio.value === 'loopback') {
        state.settings.draft['webui.host'] = '127.0.0.1';
        settingsSetFieldError('settings-webui-custom-host', '');
      } else if (radio.value === 'all') {
        state.settings.draft['webui.host'] = '0.0.0.0';
        settingsSetFieldError('settings-webui-custom-host', '');
      } else {
        const current = String($('settings-webui-custom-host').value || '').trim();
        state.settings.draft['webui.host'] = current || '::';
      }
      renderSettingsForm();
      if (radio.value === 'custom') $('settings-webui-custom-host')?.focus();
    });
  }
  const customHostEl = $('settings-webui-custom-host');
  customHostEl.addEventListener('input', () => {
    state.settings.resetKeys.delete('webui.host');
    state.settings.draft['webui.host'] = customHostEl.value.trim();
    if (customHostEl.getAttribute('aria-invalid') === 'true') settingsValidateField('webui.host');
    renderSettingsWizardAndPreviews();
    syncSettingsDirtyBar();
  });
  customHostEl.addEventListener('blur', () => settingsValidateField('webui.host', { announce: true }));

  $('settings-non-loopback-ack').addEventListener('change', (ev) => {
    state.settings.nonLoopbackAck = Boolean(ev.target.checked);
  });

  for (const [key, inputId] of Object.entries(settingsInputIds)) {
    const el = $(inputId);
    if (!el) continue;
    const isBool = el.type === 'checkbox';
    const isInt = ['webui.port', 'onebot_post.port', 'qqguild_webhook.port', 'webui.buffer_limit', 'webui.plugin_page_cache', 'plugin.restart_gate'].includes(key);
    const isNumber = ['system.save_timeout', 'plugin.restart_interval_minutes'].includes(key);
    const onValueChange = (announceError) => {
      state.settings.resetKeys.delete(key);
      if (isBool) {
        state.settings.draft[key] = Boolean(el.checked);
      } else if (key === 'system.language') {
        state.settings.draft[key] = el.value || null;
      } else if (isInt || isNumber) {
        state.settings.draft[key] = el.value.trim() === '' ? '' : Number(el.value);
      } else {
        state.settings.draft[key] = el.value.trim();
      }
      if (key === 'plugin.enable_auto_restart') renderSettingsForm();
      else {
        if (announceError) settingsValidateField(key, { announce: true });
        else if (el.getAttribute('aria-invalid') === 'true') settingsValidateField(key);
        if (['webui.port', 'onebot_post.host', 'onebot_post.port', 'qqguild_webhook.host', 'qqguild_webhook.port', 'qqguild_webhook.xpath'].includes(key)) {
          renderSettingsWizardAndPreviews();
        }
        syncSettingsDirtyBar();
      }
    };
    el.addEventListener(isBool || el.tagName === 'SELECT' ? 'change' : 'input', () => onValueChange(false));
    if (!isBool && el.tagName !== 'SELECT') {
      el.addEventListener('blur', () => onValueChange(true));
    }
  }

  bind('settings-restart-at-add', addSettingsRestartAtTime);
  $('settings-restart-at-input').addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.isComposing) return;
    event.preventDefault();
    addSettingsRestartAtTime();
  });
  $('settings-restart-at-input').addEventListener('input', () => {
    if ($('settings-restart-at-input').getAttribute('aria-invalid') === 'true') {
      settingsSetFieldError('settings-restart-at-input', '');
    }
  });

  bind('settings-form', saveSettingsForm, 'submit');
  bind('settings-discard-bar', () => {
    if (state.settings.mode === 'raw') discardSettingsRaw();
    else discardSettingsForm();
  });
  bind('settings-save-bar', () => {
    if (state.settings.mode === 'raw') return saveSettingsRaw();
    return saveSettingsForm();
  });

  // Raw JSON 编辑器
  const rawTextarea = $('settings-raw-textarea');
  const onRawTextEdited = () => {
    const r = state.settings.raw;
    r.validateSeq++;
    r.validating = false;
    r.liveValidating = false;
    r.liveValidateFailed = false;
    r.text = rawTextarea.value;
    r.dirtySinceValidate = true;
    renderSettingsRaw();
    scheduleSettingsRawLiveValidate(240);
  };
  rawTextarea.addEventListener('input', onRawTextEdited);
  rawTextarea.addEventListener('keydown', (event) => {
    if (event.key !== 'Tab' || event.isComposing || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return;
    event.preventDefault();
    const start = rawTextarea.selectionStart;
    const end = rawTextarea.selectionEnd;
    if (typeof rawTextarea.setRangeText === 'function') {
      rawTextarea.setRangeText('    ', start, end, 'end');
    } else {
      rawTextarea.value = rawTextarea.value.slice(0, start) + '    ' + rawTextarea.value.slice(end);
      rawTextarea.selectionStart = rawTextarea.selectionEnd = start + 4;
    }
    onRawTextEdited();
  });
  bind('settings-raw-validate-btn', () => validateSettingsRaw());
  bind('settings-raw-format-btn', formatSettingsRaw);
  bind('settings-raw-fill-btn', fillPartialSettingsRaw);
  bind('settings-raw-diff-toggle', async () => {
    const r = state.settings.raw;
    r.diffOpen = !r.diffOpen;
    renderSettingsRaw();
    if (r.diffOpen && (r.dirtySinceValidate || !r.validation)) {
      await validateSettingsRaw({ live: true });
    }
  });
  bind('settings-raw-discard-btn', discardSettingsRaw);
  bind('settings-raw-save-btn', saveSettingsRaw);

  // 原生 <dialog> 关闭与 returnValue 立即清空
  const confirmDialog = $('settings-confirm-dialog');
  bind('settings-confirm-cancel', () => {
    confirmDialog.returnValue = 'cancel';
    closeDialogSmooth(confirmDialog);
  });
  bind('settings-confirm-submit', () => {
    confirmDialog.returnValue = 'confirm';
    closeDialogSmooth(confirmDialog);
  });
  confirmDialog.addEventListener('cancel', () => {
    confirmDialog.returnValue = 'cancel';
  });
  confirmDialog.addEventListener('close', () => {
    const choice = confirmDialog.returnValue;
    confirmDialog.returnValue = '';
    const resolve = settingsConfirmResolver;
    settingsConfirmResolver = null;
    resolve?.(choice === 'confirm');
  });

  const restartDialog = $('settings-restart-dialog');
  restartDialog.addEventListener('close', () => {
    restartDialog.returnValue = '';
    stopSettingsRedirectCountdown();
  });
}
bindSettingsEvents();
