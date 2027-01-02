'use strict';

// 韵律源点 (Arcaea) 主题行为模块：
// 全屏 60fps PURE 菱形光棱爆发画布、四枚多切面菱晶状态卡徽章、
// 侧栏与登录页 45° 双框菱形源点纹章、光之侧与对立侧多层上下浮动韵律残片背景层、#connection 共鸣态同步；
// 严格遵循离线 CSP（不注入 <style>、零外链）与完整 unmount() 清理契约。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['arcaea'] = (() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const MAX_PURE_BURSTS = 14;
  const PURE_BASE_DURATION_MS = 560;

  // 四张状态卡对应四枚原创多切面菱晶（按顺序：晴空青 / 源点紫 / 绯红星芒 / 翡翠绿）
  const CARD_DIAMONDS = [
    { key: 'cyan', hi: '#c6f1ff', mid: '#3fa8de', deep: '#145f96', rim: '#e8fbff', shade: '#0d426c', star: false },
    { key: 'violet', hi: '#f7d4ff', mid: '#b44cb3', deep: '#5d297a', rim: '#fff0ff', shade: '#3a124d', star: false },
    { key: 'crimson', hi: '#ffd0da', mid: '#d43056', deep: '#7c122e', rim: '#ffeaf0', shade: '#52081b', star: true },
    { key: 'emerald', hi: '#dcffe3', mid: '#58b86a', deep: '#226639', rim: '#eefff2', shade: '#124224', star: false },
  ];

  // 背景多层上下浮动韵律残片（近/中/远三层景深 + 5 种玻璃切面轮廓，随光之侧 / 对立侧自动换色）
  const ATMO_SHARDS = [
    // 近景大型棱镜残片（边缘构图，柔和半透明上下缓浮）
    { shard: 'cyan', shape: 'kite', depth: 'near', x: '20%', y: '72%', s: '66px', rot: '-14deg', amp: '20px', dx: '5px', dur: '8.8s', delay: '-1.4s', op: '0.26' },
    { shard: 'magenta', shape: 'spear', depth: 'near', x: '87%', y: '22%', s: '62px', rot: '16deg', amp: '22px', dx: '-6px', dur: '9.4s', delay: '-4.2s', op: '0.25' },
    { shard: 'violet', shape: 'diamond', depth: 'near', x: '77%', y: '70%', s: '72px', rot: '11deg', amp: '19px', dx: '5px', dur: '10.2s', delay: '-6.1s', op: '0.24' },
    { shard: 'pearl', shape: 'tri', depth: 'near', x: '5%', y: '26%', s: '58px', rot: '-18deg', amp: '18px', dx: '4px', dur: '9.0s', delay: '-2.8s', op: '0.23' },
    { shard: 'ice', shape: 'oct', depth: 'near', x: '46%', y: '80%', s: '60px', rot: '8deg', amp: '17px', dx: '-4px', dur: '9.8s', delay: '-5.0s', op: '0.24' },

    // 中景经典韵律残片（主力浮晶层，错峰上下呼吸浮动）
    { shard: 'cyan', shape: 'diamond', depth: 'mid', x: '25%', y: '20%', s: '34px', rot: '-10deg', amp: '15px', dx: '4px', dur: '6.4s', delay: '-0.8s', op: '0.38' },
    { shard: 'violet', shape: 'spear', depth: 'mid', x: '37%', y: '56%', s: '38px', rot: '18deg', amp: '17px', dx: '-5px', dur: '7.2s', delay: '-3.1s', op: '0.35' },
    { shard: 'magenta', shape: 'kite', depth: 'mid', x: '61%', y: '18%', s: '42px', rot: '-12deg', amp: '16px', dx: '4px', dur: '6.8s', delay: '-2.2s', op: '0.36' },
    { shard: 'crimson', shape: 'diamond', depth: 'mid', x: '71%', y: '44%', s: '32px', rot: '14deg', amp: '14px', dx: '-3px', dur: '6.0s', delay: '-4.7s', op: '0.34' },
    { shard: 'emerald', shape: 'tri', depth: 'mid', x: '84%', y: '56%', s: '36px', rot: '-20deg', amp: '16px', dx: '4px', dur: '7.5s', delay: '-1.9s', op: '0.33' },
    { shard: 'ice', shape: 'spear', depth: 'mid', x: '92%', y: '78%', s: '40px', rot: '12deg', amp: '18px', dx: '-5px', dur: '7.9s', delay: '-5.4s', op: '0.38' },
    { shard: 'pearl', shape: 'oct', depth: 'mid', x: '54%', y: '48%', s: '34px', rot: '-8deg', amp: '13px', dx: '3px', dur: '6.6s', delay: '-3.6s', op: '0.32' },
    { shard: 'cyan', shape: 'tri', depth: 'mid', x: '31%', y: '82%', s: '36px', rot: '22deg', amp: '15px', dx: '-4px', dur: '7.1s', delay: '-0.5s', op: '0.36' },
    { shard: 'magenta', shape: 'diamond', depth: 'mid', x: '63%', y: '79%', s: '38px', rot: '-15deg', amp: '17px', dx: '5px', dur: '6.9s', delay: '-4.0s', op: '0.35' },
    { shard: 'violet', shape: 'kite', depth: 'mid', x: '12%', y: '62%', s: '40px', rot: '10deg', amp: '16px', dx: '3px', dur: '7.6s', delay: '-2.6s', op: '0.34' },
    { shard: 'ice', shape: 'diamond', depth: 'mid', x: '78%', y: '14%', s: '30px', rot: '-6deg', amp: '13px', dx: '-3px', dur: '5.8s', delay: '-1.2s', op: '0.38' },
    { shard: 'pearl', shape: 'spear', depth: 'mid', x: '43%', y: '28%', s: '32px', rot: '15deg', amp: '14px', dx: '4px', dur: '6.3s', delay: '-4.9s', op: '0.31' },

    // 远景细碎晶尘残片（轻盈漂浮，拉开空间层次）
    { shard: 'ice', shape: 'diamond', depth: 'far', x: '16%', y: '40%', s: '18px', rot: '12deg', amp: '10px', dx: '2px', dur: '6.8s', delay: '-1.7s', op: '0.32' },
    { shard: 'cyan', shape: 'tri', depth: 'far', x: '28%', y: '44%', s: '20px', rot: '-18deg', amp: '11px', dx: '-2px', dur: '7.4s', delay: '-3.9s', op: '0.28' },
    { shard: 'violet', shape: 'oct', depth: 'far', x: '49%', y: '14%', s: '22px', rot: '6deg', amp: '9px', dx: '3px', dur: '8.1s', delay: '-0.9s', op: '0.30' },
    { shard: 'magenta', shape: 'diamond', depth: 'far', x: '66%', y: '33%', s: '17px', rot: '-11deg', amp: '10px', dx: '-2px', dur: '6.5s', delay: '-5.2s', op: '0.31' },
    { shard: 'crimson', shape: 'tri', depth: 'far', x: '57%', y: '66%', s: '19px', rot: '24deg', amp: '11px', dx: '2px', dur: '7.8s', delay: '-2.4s', op: '0.28' },
    { shard: 'emerald', shape: 'diamond', depth: 'far', x: '91%', y: '40%', s: '21px', rot: '-14deg', amp: '12px', dx: '-3px', dur: '7.2s', delay: '-4.5s', op: '0.29' },
    { shard: 'pearl', shape: 'kite', depth: 'far', x: '8%', y: '84%', s: '22px', rot: '16deg', amp: '10px', dx: '3px', dur: '8.4s', delay: '-3.3s', op: '0.30' },
    { shard: 'cyan', shape: 'spear', depth: 'far', x: '73%', y: '89%', s: '18px', rot: '-20deg', amp: '9px', dx: '-2px', dur: '6.7s', delay: '-1.1s', op: '0.32' },
    { shard: 'ice', shape: 'oct', depth: 'far', x: '34%', y: '69%', s: '16px', rot: '9deg', amp: '10px', dx: '2px', dur: '7.9s', delay: '-5.8s', op: '0.29' },
  ];

  const COPY = {
    connectionResonating: { 'zh-CN': '共鸣中', 'en-US': 'Resonating' },
    crestTitle: { 'zh-CN': '韵律源点', 'en-US': 'Arcaea' },
  };

  let mounted = false;
  let currentContext = null;
  let gradientCounter = 0;

  let atmosphere = null;
  let pureCanvas = null;
  let pureCtx = null;
  let pureWidth = 0;
  let pureHeight = 0;
  let pureDpr = 1;
  let pureBursts = [];
  let pureRaf = null;
  let pureArt = null;

  let sidebarCrest = null;
  let loginCrest = null;

  let cardObserver = null;
  let connectionSource = null;
  let connectionObserver = null;
  let suppressConnectionMutation = false;
  let appliedConnectionOverride = false;
  let savedConnectedText = '';

  let motionMedia = null;
  let forcedColorsMedia = null;

  function textOf(key) {
    const entry = COPY[key];
    return currentContext ? currentContext.localize(entry) : entry['zh-CN'];
  }

  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) {
      node.setAttribute(key, String(value));
    }
    return node;
  }

  function prefersReducedMotion() {
    return Boolean(motionMedia?.matches);
  }

  function getMotionScale() {
    if (prefersReducedMotion()) return 0;
    if (typeof getComputedStyle !== 'function' || !document.documentElement) return 1;
    const raw = getComputedStyle(document.documentElement)
      .getPropertyValue('--motion-scale')
      .trim();
    const num = Number.parseFloat(raw);
    return Number.isFinite(num) ? Math.max(0, num) : 1;
  }

  function isMotionActive() {
    return mounted && !document.hidden && !forcedColorsMedia?.matches && getMotionScale() > 0;
  }

  function isPluginIframeDocument() {
    if (document.getElementById('shell') || document.getElementById('login')) return false;
    try {
      return window.self !== window.top;
    } catch {
      return true;
    }
  }

  // ===== 1:1 原创多切面菱晶徽章（严格对称 viewBox 0 0 32 32，几何中心 16,16） =====
  function createDiamondSvg(spec, size = 30) {
    gradientCounter += 1;
    const gradId = `arc-dg-${spec.key}-${gradientCounter}`;
    const svg = svgEl('svg', {
      class: 'arc-diamond-svg',
      width: size,
      height: size,
      viewBox: '0 0 32 32',
      preserveAspectRatio: 'xMidYMid meet',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });

    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', {
      id: gradId,
      x1: '4',
      y1: '2',
      x2: '28',
      y2: '30',
      gradientUnits: 'userSpaceOnUse',
    });
    grad.append(
      svgEl('stop', { offset: '0%', 'stop-color': spec.hi }),
      svgEl('stop', { offset: '52%', 'stop-color': spec.mid }),
      svgEl('stop', { offset: '100%', 'stop-color': spec.deep }),
    );
    defs.append(grad);
    svg.append(defs);

    svg.append(
      svgEl('polygon', {
        points: '16,2 30,16 16,30 2,16',
        fill: `url(#${gradId})`,
        stroke: spec.rim,
        'stroke-width': '1.25',
        'stroke-linejoin': 'miter',
      }),
      svgEl('polygon', {
        points: '16,2 16,16 2,16',
        fill: '#ffffff',
        opacity: '0.54',
      }),
      svgEl('polygon', {
        points: '16,16 30,16 16,30',
        fill: spec.shade,
        opacity: '0.44',
      }),
    );

    if (spec.star) {
      svg.append(
        svgEl('path', {
          d: 'M16,8.5 L17.6,14.4 L23.5,16 L17.6,17.6 L16,23.5 L14.4,17.6 L8.5,16 L14.4,14.4 Z',
          fill: '#ffffff',
          opacity: '0.94',
        }),
      );
    } else {
      svg.append(
        svgEl('polygon', {
          points: '16,7.5 24.5,16 16,24.5 7.5,16',
          fill: 'none',
          stroke: '#ffffff',
          'stroke-opacity': '0.82',
          'stroke-width': '0.95',
        }),
        svgEl('polygon', {
          points: '16,12 20,16 16,20 12,16',
          fill: '#ffffff',
          opacity: '0.32',
        }),
      );
    }

    return svg;
  }

  // ===== 1:1 原创 45° 双框菱形源点纹章（侧栏与登录页，严格居中 20,20） =====
  function createCrestSvg(size = 30) {
    gradientCounter += 1;
    const gradId = `arc-cg-${gradientCounter}`;
    const svg = svgEl('svg', {
      class: 'arc-crest-svg',
      width: size,
      height: size,
      viewBox: '0 0 40 40',
      preserveAspectRatio: 'xMidYMid meet',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });

    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', {
      id: gradId,
      x1: '6',
      y1: '4',
      x2: '34',
      y2: '36',
      gradientUnits: 'userSpaceOnUse',
    });
    grad.append(
      svgEl('stop', { offset: '0%', 'stop-color': '#5cc8f2' }),
      svgEl('stop', { offset: '52%', 'stop-color': '#7c5cc4' }),
      svgEl('stop', { offset: '100%', 'stop-color': '#c84aa0' }),
    );
    defs.append(grad);
    svg.append(defs);

    svg.append(
      svgEl('polygon', {
        points: '20,2 38,20 20,38 2,20',
        fill: `url(#${gradId})`,
        'fill-opacity': '0.18',
        stroke: `url(#${gradId})`,
        'stroke-width': '1.6',
      }),
      svgEl('polygon', {
        points: '20,6.5 33.5,20 20,33.5 6.5,20',
        fill: 'none',
        stroke: 'currentColor',
        'stroke-opacity': '0.38',
        'stroke-width': '0.95',
      }),
      svgEl('polygon', {
        points: '20,10 27,20 20,30 13,20',
        fill: `url(#${gradId})`,
      }),
      svgEl('polygon', {
        points: '20,10 20,20 13,20',
        fill: '#ffffff',
        opacity: '0.68',
      }),
      svgEl('polygon', {
        points: '20,20 27,20 20,30',
        fill: '#2c1642',
        opacity: '0.46',
      }),
      svgEl('path', {
        d: 'M20,14 L21.1,18.9 L26,20 L21.1,21.1 L20,26 L18.9,21.1 L14,20 L18.9,18.9 Z',
        fill: '#ffffff',
        opacity: '0.92',
      }),
    );

    return svg;
  }

  function createCrestMedallion(extraClass, svgSize) {
    const badge = document.createElement('span');
    badge.className = extraClass ? `arc-crest ${extraClass}` : 'arc-crest';
    badge.setAttribute('aria-hidden', 'true');
    badge.title = textOf('crestTitle');
    badge.append(createCrestSvg(svgSize));
    return badge;
  }

  // ===== 1:1 原创多切面 Arcaea 韵律残片（5 种玻璃棱镜轮廓，纯矢量零外链） =====
  function createMemoryShardSvg(item) {
    const viewBoxes = {
      diamond: '0 0 36 52',
      spear: '0 0 32 58',
      kite: '0 0 42 54',
      tri: '0 0 44 44',
      oct: '0 0 44 44',
    };
    const svg = svgEl('svg', {
      class: 'arc-atmo-shard',
      viewBox: viewBoxes[item.shape] || '0 0 36 52',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });
    svg.dataset.arcShard = item.shard;
    svg.dataset.arcShape = item.shape;
    svg.dataset.arcDepth = item.depth;
    svg.style.setProperty('--arc-x', item.x);
    svg.style.setProperty('--arc-y', item.y);
    svg.style.setProperty('--arc-s', item.s);
    svg.style.setProperty('--arc-rot', item.rot);
    svg.style.setProperty('--arc-amp', item.amp);
    svg.style.setProperty('--arc-dx', item.dx);
    svg.style.setProperty('--arc-dur', item.dur);
    svg.style.setProperty('--arc-delay', item.delay);
    svg.style.setProperty('--arc-op', item.op);

    if (item.shape === 'spear') {
      svg.append(
        svgEl('polygon', {
          points: '18,2 30,22 14,56 3,29',
          fill: 'currentColor',
          'fill-opacity': '0.24',
          stroke: 'currentColor',
          'stroke-width': '1.25',
          'stroke-linejoin': 'miter',
        }),
        svgEl('polygon', {
          points: '18,2 16,27 3,29',
          fill: '#ffffff',
          opacity: '0.56',
        }),
        svgEl('polygon', {
          points: '16,27 30,22 14,56',
          fill: 'currentColor',
          'fill-opacity': '0.22',
        }),
        svgEl('polyline', {
          points: '18,2 16,27 14,56',
          stroke: '#ffffff',
          'stroke-opacity': '0.62',
          'stroke-width': '0.85',
        }),
      );
    } else if (item.shape === 'kite') {
      svg.append(
        svgEl('polygon', {
          points: '22,2 40,18 19,52 3,23',
          fill: 'currentColor',
          'fill-opacity': '0.22',
          stroke: 'currentColor',
          'stroke-width': '1.25',
          'stroke-linejoin': 'miter',
        }),
        svgEl('polygon', {
          points: '22,2 21,22 3,23',
          fill: '#ffffff',
          opacity: '0.58',
        }),
        svgEl('polygon', {
          points: '21,22 40,18 19,52',
          fill: 'currentColor',
          'fill-opacity': '0.26',
        }),
        svgEl('polygon', {
          points: '21,10 31,20 20,38 11,22',
          fill: 'none',
          stroke: '#ffffff',
          'stroke-opacity': '0.52',
          'stroke-width': '0.85',
        }),
      );
    } else if (item.shape === 'tri') {
      svg.append(
        svgEl('polygon', {
          points: '22,3 41,37 4,32',
          fill: 'currentColor',
          'fill-opacity': '0.22',
          stroke: 'currentColor',
          'stroke-width': '1.25',
          'stroke-linejoin': 'miter',
        }),
        svgEl('polygon', {
          points: '22,3 23,24 4,32',
          fill: '#ffffff',
          opacity: '0.54',
        }),
        svgEl('polygon', {
          points: '23,24 41,37 4,32',
          fill: 'currentColor',
          'fill-opacity': '0.24',
        }),
        svgEl('polygon', {
          points: '22,12 32,31 12,28',
          fill: 'none',
          stroke: '#ffffff',
          'stroke-opacity': '0.5',
          'stroke-width': '0.85',
        }),
      );
    } else if (item.shape === 'oct') {
      svg.append(
        svgEl('polygon', {
          points: '22,2 42,22 22,42 2,22',
          fill: 'currentColor',
          'fill-opacity': '0.2',
          stroke: 'currentColor',
          'stroke-width': '1.25',
          'stroke-linejoin': 'miter',
        }),
        svgEl('polygon', {
          points: '22,2 22,22 2,22',
          fill: '#ffffff',
          opacity: '0.5',
        }),
        svgEl('polygon', {
          points: '22,9 35,22 22,35 9,22',
          fill: 'currentColor',
          'fill-opacity': '0.18',
          stroke: '#ffffff',
          'stroke-opacity': '0.68',
          'stroke-width': '0.9',
        }),
        svgEl('path', {
          d: 'M22,15 L23.3,20.7 L29,22 L23.3,23.3 L22,29 L20.7,23.3 L15,22 L20.7,20.7 Z',
          fill: '#ffffff',
          opacity: '0.78',
        }),
      );
    } else {
      svg.append(
        svgEl('polygon', {
          points: '18,2 34,26 18,50 2,26',
          fill: 'currentColor',
          'fill-opacity': '0.24',
          stroke: 'currentColor',
          'stroke-width': '1.25',
          'stroke-linejoin': 'miter',
        }),
        svgEl('polygon', {
          points: '18,2 18,26 2,26',
          fill: '#ffffff',
          opacity: '0.58',
        }),
        svgEl('polygon', {
          points: '18,26 34,26 18,50',
          fill: 'currentColor',
          'fill-opacity': '0.24',
        }),
        svgEl('polygon', {
          points: '18,11 26,26 18,41 10,26',
          fill: 'none',
          stroke: '#ffffff',
          'stroke-opacity': '0.55',
          'stroke-width': '0.85',
        }),
      );
    }

    return svg;
  }

  function buildAtmosphere() {
    const layer = document.createElement('div');
    layer.className = 'arc-atmosphere';
    layer.setAttribute('aria-hidden', 'true');

    for (const item of ATMO_SHARDS) {
      layer.append(createMemoryShardSvg(item));
    }

    return layer;
  }

  // ===== 60fps 全屏 PURE 菱形光棱爆发画布引擎 =====
  function ensurePureCanvasSize() {
    if (!pureCanvas) return;
    const width = Math.max(1, window.innerWidth || document.documentElement.clientWidth || 1);
    const height = Math.max(1, window.innerHeight || document.documentElement.clientHeight || 1);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (width === pureWidth && height === pureHeight && dpr === pureDpr) return;
    pureWidth = width;
    pureHeight = height;
    pureDpr = dpr;
    pureCanvas.width = Math.round(width * dpr);
    pureCanvas.height = Math.round(height * dpr);
    if (pureCtx) {
      pureCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
  }

  function showPurePopover() {
    if (!pureCanvas?.isConnected || typeof pureCanvas.showPopover !== 'function') return;
    try {
      const open = pureCanvas.matches(':popover-open');
      if (open && document.querySelector('dialog:modal')) {
        pureCanvas.hidePopover();
        pureCanvas.showPopover();
      } else if (!open) {
        pureCanvas.showPopover();
      }
    } catch {
      // Ignore environments where Popover API is unavailable or restricted.
    }
  }

  function hidePurePopover() {
    if (!pureCanvas || typeof pureCanvas.hidePopover !== 'function') return;
    try {
      if (pureCanvas.matches(':popover-open')) {
        pureCanvas.hidePopover();
      }
    } catch {
      // Ignore already-closed or detached popover during teardown.
    }
  }

  function clearPure() {
    if (pureRaf !== null) {
      cancelAnimationFrame(pureRaf);
      pureRaf = null;
    }
    pureBursts = [];
    if (pureCtx && pureCanvas) {
      pureCtx.clearRect(0, 0, pureWidth, pureHeight);
    }
    if (pureCanvas) {
      delete pureCanvas.dataset.arcPureActive;
      hidePurePopover();
    }
  }

  // 预渲染冰青核闪、双层 45° 菱形光框与炫彩 PURE 浮字精灵，避免每帧重复计算阴影与渐变
  function pureSprite(width, height, paint) {
    const canvas = document.createElement('canvas');
    canvas.width = width * 2;
    canvas.height = height * 2;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(2, 0, 0, 2, width, height);
    paint(ctx);
    return canvas;
  }

  function buildPureArt() {
    return {
      core: pureSprite(72, 72, (ctx) => {
        const g = ctx.createRadialGradient(0, 0, 0, 0, 0, 34);
        g.addColorStop(0, 'rgba(255, 255, 255, 0.96)');
        g.addColorStop(0.45, 'rgba(116, 224, 255, 0.62)');
        g.addColorStop(1, 'rgba(206, 98, 245, 0)');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(0, 0, 34, 0, Math.PI * 2);
        ctx.fill();
      }),
      outerHalo: pureSprite(168, 168, (ctx) => {
        ctx.save();
        ctx.rotate(Math.PI / 4);
        ctx.shadowColor = 'rgba(116, 224, 255, 0.92)';
        ctx.shadowBlur = 14;
        ctx.strokeStyle = 'rgba(235, 249, 255, 0.96)';
        ctx.lineWidth = 2.4;
        ctx.strokeRect(-42, -42, 84, 84);
        ctx.restore();
      }),
      innerHalo: pureSprite(120, 120, (ctx) => {
        ctx.save();
        ctx.rotate(Math.PI / 4);
        ctx.shadowColor = 'rgba(218, 92, 232, 0.88)';
        ctx.shadowBlur = 12;
        ctx.strokeStyle = 'rgba(234, 134, 255, 0.82)';
        ctx.lineWidth = 1.6;
        ctx.strokeRect(-32, -32, 64, 64);
        ctx.restore();
      }),
      text: pureSprite(108, 42, (ctx) => {
        ctx.font = '700 16px "Titillium Web", "Exo 2", sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.lineJoin = 'round';
        ctx.lineWidth = 3.4;
        ctx.strokeStyle = 'rgba(28, 12, 48, 0.90)';
        ctx.strokeText('PURE', 0, 0);
        const tg = ctx.createLinearGradient(-26, -8, 26, 8);
        tg.addColorStop(0, '#9bf0ff');
        tg.addColorStop(0.5, '#ffffff');
        tg.addColorStop(1, '#f4a8ff');
        ctx.shadowColor = 'rgba(116, 224, 255, 0.55)';
        ctx.shadowBlur = 10;
        ctx.fillStyle = tg;
        ctx.fillText('PURE', 0, 0);
      }),
    };
  }

  function drawPureBurst(b, t) {
    const ctx = pureCtx;
    const ease = 1 - (1 - t) ** 3;
    const alpha = t < 0.22 ? 1 : 1 - (t - 0.22) / 0.78;
    ctx.save();
    ctx.translate(b.x, b.y);

    // 1. 中心冰青核闪
    if (t < 0.44) {
      const ft = 1 - t / 0.44;
      const r = 34 * (0.52 + (1 - ft) * 0.72);
      ctx.globalAlpha = ft;
      ctx.drawImage(pureArt.core, -r, -r, 2 * r, 2 * r);
    }

    // 2. 双层 45° 外扩菱形棱镜框（外层冰青 / 内层品红紫）
    const outerHalf = 10 + ease * 36;
    const outerScale = outerHalf / 42;
    const outerDraw = 84 * outerScale;
    ctx.globalAlpha = alpha * 0.96;
    ctx.drawImage(pureArt.outerHalo, -outerDraw, -outerDraw, 2 * outerDraw, 2 * outerDraw);

    const innerHalf = 6 + ease * 24;
    const innerScale = innerHalf / 32;
    const innerDraw = 60 * innerScale;
    ctx.globalAlpha = alpha * 0.78;
    ctx.drawImage(pureArt.innerHalo, -innerDraw, -innerDraw, 2 * innerDraw, 2 * innerDraw);

    // 3. 12 枚锐利四角菱形碎晶旋转散射
    for (const sh of b.shards) {
      const dist = 6 + ease * sh.speed;
      const sx = Math.cos(sh.ang) * dist;
      const sy = Math.sin(sh.ang) * dist;
      const sz = Math.max(0.8, sh.size * (1 - t * 0.52));
      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(sh.rot + ease * 1.4);
      ctx.globalAlpha = alpha * 0.92;
      ctx.fillStyle = sh.tone;
      ctx.beginPath();
      ctx.moveTo(0, -sz);
      ctx.lineTo(sz * 0.68, 0);
      ctx.lineTo(0, sz);
      ctx.lineTo(-sz * 0.68, 0);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }

    // 4. 炫彩渐变 PURE 浮字（首帧即清晰可见，避免同步抓帧缺失）
    const textAlpha = t < 0.14 ? 0.82 + (t / 0.14) * 0.18 : (t < 0.68 ? 1 : 1 - (t - 0.68) / 0.32);
    const textScale = t < 0.16 ? 0.86 + (t / 0.16) * 0.22 : 1.08 - ((t - 0.16) / 0.84) * 0.1;
    ctx.globalAlpha = Math.max(0, textAlpha);
    ctx.translate(0, -12 - ease * 24);
    ctx.scale(textScale, textScale);
    ctx.drawImage(pureArt.text, -54, -21, 108, 42);
    ctx.restore();
  }

  function erasePureBurst(burst) {
    // 最大外扩菱框旋转后对角线约 65px + 发光晕余量，使用 208x208 脏矩形安全覆盖
    pureCtx.clearRect(burst.x - 104, burst.y - 104, 208, 208);
  }

  function drawPureFrame(now) {
    // 先擦除全部旧位置再绘制新帧，避免多触点清除区域相互覆盖
    for (const b of pureBursts) erasePureBurst(b);
    let alive = 0;
    for (const b of pureBursts) {
      const t = Math.max(0, now - b.start) / b.duration;
      if (t >= 1) continue;
      pureBursts[alive++] = b;
      drawPureBurst(b, t);
    }
    pureBursts.length = alive;
    return alive > 0;
  }

  function tickPure(now) {
    if (!isMotionActive()) {
      clearPure();
      return;
    }
    const active = drawPureFrame(now);
    if (active) {
      pureRaf = requestAnimationFrame(tickPure);
    } else {
      pureRaf = null;
      if (pureCanvas) {
        delete pureCanvas.dataset.arcPureActive;
        hidePurePopover();
      }
    }
  }

  function spawnPureBurst(x, y) {
    if (!mounted || !pureCtx) return;
    if (!isMotionActive()) {
      clearPure();
      return;
    }
    const scale = getMotionScale();
    if (scale <= 0) {
      clearPure();
      return;
    }
    ensurePureCanvasSize();
    if (!pureArt) pureArt = buildPureArt();
    if (pureBursts.length >= MAX_PURE_BURSTS) {
      erasePureBurst(pureBursts.shift());
    }

    const shards = [];
    for (let i = 0; i < 12; i += 1) {
      const ang = (i * Math.PI * 2) / 12 + (Math.random() - 0.5) * 0.25;
      shards.push({
        ang,
        speed: 22 + Math.random() * 34,
        size: 3 + Math.random() * 3.5,
        rot: Math.random() * Math.PI,
        tone: i % 3 === 0 ? '#5ce1ff' : i % 3 === 1 ? '#e276ff' : '#ffffff',
      });
    }

    const burst = {
      x,
      y,
      start: performance.now(),
      duration: Math.round(PURE_BASE_DURATION_MS * Math.max(0.25, scale)),
      shards,
    };
    pureBursts.push(burst);

    showPurePopover();
    drawPureBurst(burst, 0);
    if (pureRaf === null) {
      pureCanvas.dataset.arcPureActive = 'true';
      pureRaf = requestAnimationFrame(tickPure);
    }
  }

  function onWindowResize() {
    if (!mounted || !pureBursts.length) return;
    if (!isMotionActive()) {
      clearPure();
      return;
    }
    ensurePureCanvasSize();
    drawPureFrame(performance.now());
  }

  function onVisibilityChange() {
    if (!mounted) return;
    if (document.hidden) clearPure();
  }

  function onMotionChange() {
    if (!mounted) return;
    if (!isMotionActive()) clearPure();
  }

  // ===== 仪表盘 4 张状态卡菱晶装饰（绝不改动原卡任何文案） =====
  function decorateStatusCards() {
    const cards = document.querySelectorAll('#status-cards .card');
    cards.forEach((card, index) => {
      const spec = CARD_DIAMONDS[index % CARD_DIAMONDS.length];
      const existing = card.querySelector('.arc-card-diamond');
      if (existing) {
        if (existing.dataset.arcDiamond === spec.key) return;
        existing.remove();
      }
      const medallion = document.createElement('span');
      medallion.className = 'arc-card-diamond';
      medallion.dataset.arcDiamond = spec.key;
      medallion.setAttribute('aria-hidden', 'true');
      medallion.append(createDiamondSvg(spec, 30));
      card.append(medallion);
    });
  }

  function observeStatusCards() {
    const host = document.getElementById('status-cards');
    if (!host || cardObserver) return;
    cardObserver = new MutationObserver(() => {
      if (mounted) decorateStatusCards();
    });
    cardObserver.observe(host, { childList: true });
    decorateStatusCards();
  }

  // ===== #connection 共鸣态文案与属性同步（仅已连接态显示 共鸣中 / Resonating） =====
  function localizedConnectedOriginal() {
    const translated = window.OlivOSI18N?.t?.('connected') || currentContext?.t?.('connected');
    if (translated && translated !== 'connected') return translated;
    const lang = window.OlivOSI18N?.getLanguage?.() || document.documentElement.lang || 'zh-CN';
    return lang === 'en-US' ? 'Connected' : '已连接';
  }

  function isHostConnectedText(text) {
    if (!text) return false;
    if (text === '已连接' || text === 'Connected') return true;
    const localized = localizedConnectedOriginal();
    return Boolean(localized && text === localized);
  }

  function isArcResonatingText(text) {
    return text === COPY.connectionResonating['zh-CN'] || text === COPY.connectionResonating['en-US'];
  }

  function detectNonConnectedState(text) {
    if (
      text.includes('断开')
      || text.includes('失败')
      || /disconnect|failed|offline/i.test(text)
    ) {
      return 'offline';
    }
    return 'sync';
  }

  function writeConnectionText(nextText) {
    if (!connectionSource || connectionSource.textContent === nextText) return;
    suppressConnectionMutation = true;
    try {
      connectionSource.textContent = nextText;
      connectionObserver?.takeRecords();
    } finally {
      suppressConnectionMutation = false;
    }
  }

  function syncConnectionState() {
    if (!connectionSource) return;
    const raw = (connectionSource.textContent || '').trim();
    const targetResonating = textOf('connectionResonating');

    if (isHostConnectedText(raw)) {
      savedConnectedText = raw;
      appliedConnectionOverride = true;
      connectionSource.dataset.arcState = 'connected';
      writeConnectionText(targetResonating);
      return;
    }

    if (appliedConnectionOverride && isArcResonatingText(raw)) {
      savedConnectedText = localizedConnectedOriginal();
      connectionSource.dataset.arcState = 'connected';
      writeConnectionText(targetResonating);
      return;
    }

    appliedConnectionOverride = false;
    connectionSource.dataset.arcState = detectNonConnectedState(raw);
  }

  function observeConnection() {
    connectionSource = document.getElementById('connection');
    if (!connectionSource) return;
    syncConnectionState();
    connectionObserver = new MutationObserver(() => {
      if (!mounted || suppressConnectionMutation) return;
      syncConnectionState();
    });
    connectionObserver.observe(connectionSource, {
      childList: true,
      characterData: true,
      subtree: true,
    });
  }

  function refreshCopyAndDecorations() {
    const title = textOf('crestTitle');
    if (sidebarCrest) sidebarCrest.title = title;
    if (loginCrest) loginCrest.title = title;
    if (!isMotionActive()) clearPure();
    decorateStatusCards();
    syncConnectionState();
  }

  function onThemeApplied() {
    if (!mounted) return;
    refreshCopyAndDecorations();
  }

  function onLanguageChanged() {
    if (!mounted) return;
    refreshCopyAndDecorations();
  }

  function unmount() {
    mounted = false;
    clearPure();

    cardObserver?.disconnect();
    cardObserver = null;
    connectionObserver?.disconnect();
    connectionObserver = null;

    if (connectionSource) {
      const currentText = (connectionSource.textContent || '').trim();
      if (appliedConnectionOverride && isArcResonatingText(currentText)) {
        connectionSource.textContent = localizedConnectedOriginal() || savedConnectedText || '已连接';
      }
      delete connectionSource.dataset.arcState;
    }
    connectionSource = null;
    suppressConnectionMutation = false;
    appliedConnectionOverride = false;
    savedConnectedText = '';

    document.removeEventListener('visibilitychange', onVisibilityChange);
    window.removeEventListener('resize', onWindowResize);
    window.removeEventListener('olivos:theme-applied', onThemeApplied);
    window.removeEventListener('olivos:language-changed', onLanguageChanged);
    motionMedia?.removeEventListener?.('change', onMotionChange);
    motionMedia = null;
    forcedColorsMedia?.removeEventListener?.('change', onMotionChange);
    forcedColorsMedia = null;

    atmosphere?.remove();
    pureCanvas?.remove();
    sidebarCrest?.remove();
    loginCrest?.remove();
    document.querySelectorAll(
      '.arc-card-diamond, .arc-crest, .arc-login-crest, .arc-atmosphere, .arc-pure-canvas',
    ).forEach((node) => node.remove());

    atmosphere = null;
    pureCanvas = null;
    pureCtx = null;
    pureArt = null;
    pureWidth = 0;
    pureHeight = 0;
    pureDpr = 1;
    sidebarCrest = null;
    loginCrest = null;
    currentContext = null;
  }

  return {
    press: spawnPureBurst,
    mount(context) {
      if (mounted) unmount();
      if (!context?.body || isPluginIframeDocument()) return;

      mounted = true;
      currentContext = context;
      motionMedia = typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : null;
      motionMedia?.addEventListener?.('change', onMotionChange);
      forcedColorsMedia = typeof window.matchMedia === 'function'
        ? window.matchMedia('(forced-colors: active)')
        : null;
      forcedColorsMedia?.addEventListener?.('change', onMotionChange);

      atmosphere = buildAtmosphere();
      context.body.prepend(atmosphere);

      pureCanvas = document.createElement('canvas');
      pureCanvas.className = 'arc-pure-canvas';
      pureCanvas.setAttribute('aria-hidden', 'true');
      if (typeof pureCanvas.showPopover === 'function') {
        pureCanvas.setAttribute('popover', 'manual');
      }
      pureCtx = pureCanvas.getContext?.('2d') || null;
      context.body.append(pureCanvas);
      if (pureCtx && isMotionActive()) {
        ensurePureCanvasSize();
        pureArt = buildPureArt();
      }

      const sidebarBrand = document.querySelector('#sidebar .brand');
      if (sidebarBrand) {
        sidebarCrest = createCrestMedallion('', 30);
        sidebarBrand.append(sidebarCrest);
      }

      const loginBrand = document.querySelector('#login .brand');
      if (loginBrand) {
        loginCrest = createCrestMedallion('arc-login-crest', 38);
        loginBrand.append(loginCrest);
      }

      observeConnection();
      observeStatusCards();

      document.addEventListener('visibilitychange', onVisibilityChange);
      window.addEventListener('resize', onWindowResize);
      window.addEventListener('olivos:theme-applied', onThemeApplied);
      window.addEventListener('olivos:language-changed', onLanguageChanged);

      refreshCopyAndDecorations();
    },
    update(context) {
      if (!mounted) return;
      currentContext = context;
      refreshCopyAndDecorations();
    },
    unmount,
  };
})();
