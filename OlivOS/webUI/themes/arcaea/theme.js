'use strict';

// 韵律源点 (Arcaea) 主题行为模块：
// 全屏 60fps PURE 菱形光棱爆发画布、四枚多切面菱晶状态卡徽章、
// 侧栏与登录页 45° 双框菱形源点纹章、光之侧与对立侧花窗格栅背景层、#connection 共鸣态同步；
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

  // 背景低透明度漂浮碎晶排布（颜色由 CSS 按 data-arc-shard 随浅/深模式切换）
  const ATMO_SHARDS = [
    { shard: 'cyan', x: '11%', s: '16px', dur: '25s', delay: '-4s', dx: '24px' },
    { shard: 'violet', x: '29%', s: '11px', dur: '31s', delay: '-12s', dx: '-18px' },
    { shard: 'magenta', x: '48%', s: '19px', dur: '28s', delay: '-7s', dx: '20px' },
    { shard: 'crimson', x: '67%', s: '12px', dur: '23s', delay: '-16s', dx: '-22px' },
    { shard: 'emerald', x: '81%', s: '14px', dur: '29s', delay: '-9s', dx: '15px' },
    { shard: 'ice', x: '91%', s: '10px', dur: '33s', delay: '-19s', dx: '-16px' },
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

  // ===== 1:1 原创花窗菱格与棱镜角环矢量遮罩生成器（viewBox 0 0 600 600，圆心 300,300） =====
  function createShutterFiligreeMask(side) {
    const svg = svgEl('svg', { viewBox: '0 0 600 600', fill: 'none' });
    const g = svgEl('g', {
      stroke: 'currentColor',
      'stroke-linecap': 'square',
      'stroke-linejoin': 'miter',
      fill: 'none',
    });

    // 外圈双轨几何环与十字基准线
    g.append(
      svgEl('circle', { cx: '300', cy: '300', r: '286', 'stroke-width': '2.2' }),
      svgEl('circle', { cx: '300', cy: '300', r: '266', 'stroke-width': '1.2', opacity: '0.72' }),
      svgEl('circle', { cx: '300', cy: '300', r: '188', 'stroke-width': '1.6', opacity: '0.82' }),
      svgEl('line', { x1: '300', y1: '14', x2: '300', y2: '586', 'stroke-width': '0.9', opacity: '0.45' }),
      svgEl('line', { x1: '14', y1: '300', x2: '586', y2: '300', 'stroke-width': '0.9', opacity: '0.45' }),
    );

    // 45° 旋转菱格花窗网络
    const lattice = svgEl('g', { transform: 'rotate(45 300 300)', opacity: '0.52' });
    for (let d = 120; d <= 480; d += 60) {
      lattice.append(
        svgEl('line', { x1: String(d), y1: '120', x2: String(d), y2: '480', 'stroke-width': '0.9' }),
        svgEl('line', { x1: '120', y1: String(d), x2: '480', y2: String(d), 'stroke-width': '0.9' }),
      );
    }
    g.append(lattice);

    // 双层八芒菱形星印（正方 + 45° 旋转菱形）
    g.append(
      svgEl('rect', { x: '162', y: '162', width: '276', height: '276', 'stroke-width': '1.8' }),
      svgEl('rect', {
        x: '162',
        y: '162',
        width: '276',
        height: '276',
        transform: 'rotate(45 300 300)',
        'stroke-width': '1.8',
      }),
      svgEl('polygon', {
        points: '300,66 534,300 300,534 66,300',
        'stroke-width': '2.4',
      }),
    );

    if (side === 'light') {
      // 光之侧：三层对称折角花窗三角与细腻同心菱晶环
      for (const r of [146, 108, 66]) {
        g.append(svgEl('polygon', {
          points: `300,${300 - r} ${300 + r},300 300,${300 + r} ${300 - r},300`,
          'stroke-width': r === 146 ? '1.6' : '1.2',
        }));
      }
      g.append(
        svgEl('polygon', { points: '300,18 358,76 300,134 242,76', 'stroke-width': '1.3' }),
        svgEl('polygon', { points: '300,466 358,524 300,582 242,524', 'stroke-width': '1.3' }),
        svgEl('polygon', { points: '18,300 76,242 134,300 76,358', 'stroke-width': '1.3' }),
        svgEl('polygon', { points: '466,300 524,242 582,300 524,358', 'stroke-width': '1.3' }),
      );
    } else {
      // 对立侧：锐利交错裂晶斜束与双层错位菱棱密封阵
      const beams = [
        [96, 62, 504, 538],
        [504, 62, 96, 538],
        [62, 182, 538, 418],
        [62, 418, 538, 182],
      ];
      for (const [x1, y1, x2, y2] of beams) {
        g.append(svgEl('line', { x1, y1, x2, y2, 'stroke-width': '1.5', opacity: '0.78' }));
      }
      for (const deg of [22.5, 67.5]) {
        g.append(svgEl('rect', {
          x: '204',
          y: '204',
          width: '192',
          height: '192',
          transform: `rotate(${deg} 300 300)`,
          'stroke-width': '1.5',
          opacity: '0.88',
        }));
      }
      g.append(
        svgEl('polygon', {
          points: '300,224 376,300 300,376 224,300',
          'stroke-width': '2.2',
        }),
        svgEl('path', {
          d: 'M300,248 L314,286 L352,300 L314,314 L300,352 L286,314 L248,300 L286,286 Z',
          fill: 'currentColor',
          opacity: '0.28',
        }),
      );
    }

    svg.append(g);
    const data = new XMLSerializer().serializeToString(svg);
    return `url("data:image/svg+xml,${encodeURIComponent(data)}")`;
  }

  function buildAtmosphere() {
    const layer = document.createElement('div');
    layer.className = 'arc-atmosphere';
    layer.setAttribute('aria-hidden', 'true');

    for (const side of ['light', 'conflict']) {
      const mask = createShutterFiligreeMask(side);
      for (const corner of ['tr', 'bl']) {
        const ring = document.createElement('span');
        ring.className = `arc-atmo-ring arc-atmo-ring-${corner}`;
        ring.dataset.arcSide = side;
        ring.style.webkitMaskImage = mask;
        ring.style.maskImage = mask;
        layer.append(ring);
      }
    }

    for (const item of ATMO_SHARDS) {
      const shard = svgEl('svg', {
        class: 'arc-atmo-shard',
        viewBox: '0 0 24 30',
        fill: 'none',
        'aria-hidden': 'true',
        focusable: 'false',
      });
      shard.dataset.arcShard = item.shard;
      shard.style.setProperty('--arc-x', item.x);
      shard.style.setProperty('--arc-s', item.s);
      shard.style.setProperty('--arc-dur', item.dur);
      shard.style.setProperty('--arc-delay', item.delay);
      shard.style.setProperty('--arc-dx', item.dx);
      shard.append(
        svgEl('polygon', {
          points: '12,1 23,15 12,29 1,15',
          fill: 'currentColor',
          'fill-opacity': '0.32',
          stroke: 'currentColor',
          'stroke-width': '1.2',
        }),
        svgEl('polygon', {
          points: '12,1 12,15 1,15',
          fill: '#ffffff',
          opacity: '0.45',
        }),
      );
      layer.append(shard);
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
