'use strict';

// 调律诗篇 (Lanota) 主题行为模块：
// 全屏 60fps Harmony!! 点击特效画布、四色双尖七切面六棱音矿卡片徽章、
// 侧栏与登录页三色音矿圆章、低透明星盘与飘浮晶矿背景层、#connection 调律态同步；
// 严格遵循离线 CSP（不注入 <style>、零外链）与完整 unmount() 清理契约。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['lanota'] = (() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const MAX_HARMONY_BURSTS = 12;
  const HARMONY_BASE_DURATION_MS = 620;

  // 四张状态卡对应四色双尖七切面六棱音矿（按顺序：版本蓝 / 账号紫 / 启用红 / 在线绿）
  const CARD_CRYSTALS = [
    { key: 'blue', hi: '#d6f5ff', mid: '#3eaef0', deep: '#165aa8', rim: '#eefbff' },
    { key: 'purple', hi: '#f3e6ff', mid: '#b584f7', deep: '#5a2d9c', rim: '#faf4ff' },
    { key: 'red', hi: '#ffd2d9', mid: '#f04a5e', deep: '#991828', rim: '#fff0f2' },
    { key: 'green', hi: '#d8ffe0', mid: '#44c774', deep: '#186e3b', rim: '#f2fff5' },
  ];

  // 背景低透明度飘浮音矿碎片排布（颜色由 CSS 按 data-ln-shard 随浅/深模式切换）
  const ATMO_SHARDS = [
    { shard: 'blue', x: '14%', s: '14px', dur: '26s', delay: '-4s', dx: '24px' },
    { shard: 'green', x: '36%', s: '11px', dur: '31s', delay: '-13s', dx: '-18px' },
    { shard: 'brass', x: '63%', s: '13px', dur: '28s', delay: '-8s', dx: '16px' },
    { shard: 'red', x: '84%', s: '12px', dur: '24s', delay: '-19s', dx: '-22px' },
    { shard: 'purple', x: '72%', s: '10px', dur: '33s', delay: '-11s', dx: '12px' },
  ];

  const COPY = {
    connectionTuning: { 'zh-CN': '调律中', 'en-US': 'Tuning' },
    crestTitle: { 'zh-CN': '调律诗篇', 'en-US': 'Lanota' },
  };

  let mounted = false;
  let currentContext = null;
  let gradientCounter = 0;

  let atmosphere = null;
  let harmonyCanvas = null;
  let harmonyCtx = null;
  let harmonyWidth = 0;
  let harmonyHeight = 0;
  let harmonyDpr = 1;
  let harmonyBursts = [];
  let harmonyRaf = null;

  let sidebarCrest = null;
  let loginCrest = null;

  let cardObserver = null;
  let connectionSource = null;
  let connectionObserver = null;
  let suppressConnectionMutation = false;
  let appliedConnectionOverride = false;
  let savedConnectedText = '';

  let motionMedia = null;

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
    return mounted && !document.hidden && getMotionScale() > 0;
  }

  function isPluginIframeDocument() {
    if (document.getElementById('shell') || document.getElementById('login')) return false;
    try {
      return window.self !== window.top;
    } catch {
      return true;
    }
  }

  // ===== 1:1 原创双尖七切面六棱音矿矢量图（严格对称 viewBox 0 0 28 36，中心 14,18） =====
  function createCrystalSvg(spec, width = 20, height = 26) {
    gradientCounter += 1;
    const gradId = `ln-ng-${spec.key}-${gradientCounter}`;
    const svg = svgEl('svg', {
      class: 'ln-crystal-svg',
      width,
      height,
      viewBox: '0 0 28 36',
      preserveAspectRatio: 'xMidYMid meet',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });

    const defs = svgEl('defs');
    const grad = svgEl('linearGradient', {
      id: gradId,
      x1: '5',
      y1: '2',
      x2: '23',
      y2: '34',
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
        points: '14,1.5 23.5,10 22,25.5 14,34.5 6,25.5 4.5,10',
        fill: `url(#${gradId})`,
        stroke: spec.rim,
        'stroke-width': '1.2',
        'stroke-linejoin': 'round',
      }),
      svgEl('polygon', {
        points: '14,1.5 14,12 4.5,10',
        fill: '#ffffff',
        opacity: '0.72',
      }),
      svgEl('polygon', {
        points: '14,1.5 23.5,10 14,12',
        fill: spec.hi,
        opacity: '0.58',
      }),
      svgEl('polygon', {
        points: '4.5,10 10.2,13.5 10.6,24.5 6,25.5',
        fill: '#ffffff',
        opacity: '0.46',
      }),
      svgEl('polygon', {
        points: '14,12 18.2,13.8 17.8,24.2 14,26.8 10.6,24.5 10.2,13.5',
        fill: spec.hi,
        opacity: '0.34',
      }),
      svgEl('polygon', {
        points: '23.5,10 22,25.5 17.8,24.2 18.2,13.8',
        fill: spec.deep,
        opacity: '0.52',
      }),
      svgEl('polygon', {
        points: '6,25.5 14,26.8 14,34.5',
        fill: spec.mid,
        opacity: '0.55',
      }),
      svgEl('polygon', {
        points: '22,25.5 14,34.5 14,26.8',
        fill: spec.deep,
        opacity: '0.74',
      }),
      svgEl('path', {
        d: 'M14,2 L14,12 M14,12 L10.2,13.5 L10.6,24.5 L14,26.8 L17.8,24.2 L18.2,13.8 Z'
          + ' M4.8,10.2 L10.2,13.5 M23.2,10.2 L18.2,13.8 M14,26.8 L14,34',
        stroke: '#ffffff',
        'stroke-opacity': '0.78',
        'stroke-width': '0.75',
        'stroke-linejoin': 'round',
      }),
      svgEl('path', {
        d: 'M10.5,5.2 L11.2,7.2 L13.2,7.9 L11.2,8.6 L10.5,10.6 L9.8,8.6 L7.8,7.9 L9.8,7.2 Z',
        fill: '#ffffff',
        opacity: '0.92',
      }),
    );
    return svg;
  }

  // ===== 三色音矿圆章矢量图（蓝/红/绿三晶簇，几何中心精确落在 18,18） =====
  function createCrestSvg(size = 28) {
    const svg = svgEl('svg', {
      class: 'ln-crest-svg',
      width: size,
      height: size,
      viewBox: '0 0 36 36',
      preserveAspectRatio: 'xMidYMid meet',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });

    const cluster = [
      {
        tx: 11.1,
        ty: 21.6,
        rot: -20,
        body: '0,-10 4.5,-4 4,5 0,10 -4,5 -4.5,-4',
        hiFacet: '0,-10 0,0 -4.5,-4',
        shadeFacet: '4.5,-4 4,5 0,10 0,0',
        fill: '#32a4f0',
        stroke: '#e4f7ff',
        shade: '#13529c',
      },
      {
        tx: 18.1,
        ty: 14.1,
        rot: -5,
        body: '0,-9.5 4.2,-3.8 3.8,4.6 0,9.5 -3.8,4.6 -4.2,-3.8',
        hiFacet: '0,-9.5 0,0 -4.2,-3.8',
        shadeFacet: '4.2,-3.8 3.8,4.6 0,9.5 0,0',
        fill: '#f03f52',
        stroke: '#ffe5e8',
        shade: '#991422',
      },
      {
        tx: 25.1,
        ty: 22.6,
        rot: 24,
        body: '0,-9.5 4.2,-3.8 3.8,4.6 0,9.5 -3.8,4.6 -4.2,-3.8',
        hiFacet: '0,-9.5 0,0 -4.2,-3.8',
        shadeFacet: '4.2,-3.8 3.8,4.6 0,9.5 0,0',
        fill: '#46c96e',
        stroke: '#eaffef',
        shade: '#186934',
      },
    ];

    for (const item of cluster) {
      const g = svgEl('g', { transform: `translate(${item.tx}, ${item.ty}) rotate(${item.rot})` });
      g.append(
        svgEl('polygon', {
          points: item.body,
          fill: item.fill,
          stroke: item.stroke,
          'stroke-width': '0.75',
          'stroke-linejoin': 'round',
        }),
        svgEl('polygon', {
          points: item.hiFacet,
          fill: '#ffffff',
          opacity: '0.75',
        }),
        svgEl('polygon', {
          points: item.shadeFacet,
          fill: item.shade,
          opacity: '0.6',
        }),
      );
      svg.append(g);
    }

    svg.append(
      svgEl('path', {
        d: 'M27.6,9.6 L28.2,11.2 L29.8,11.8 L28.2,12.4 L27.6,14 L27,12.4 L25.4,11.8 L27,11.2 Z',
        fill: '#ffffff',
      }),
      svgEl('circle', {
        cx: '9.1',
        cy: '10.1',
        r: '0.9',
        fill: '#ffffff',
        opacity: '0.85',
      }),
    );

    return svg;
  }

  function createCrestMedallion(extraClass, svgSize) {
    const badge = document.createElement('span');
    badge.className = extraClass ? `ln-crest ${extraClass}` : 'ln-crest';
    badge.setAttribute('aria-hidden', 'true');
    badge.title = textOf('crestTitle');
    badge.append(createCrestSvg(svgSize));
    return badge;
  }

  // ===== 1:1 原创 Lanota 调律盘 (Tune 蓝盘 / Purify 红盘) 线条勾勒矢量生成器 =====
  // 坐标系固定 viewBox 0 0 600 600，圆心 (300, 300)；全部仅以 stroke="currentColor" 线条勾勒。
  const LANOTA_NOTALIUM_RUNES = [
    'M-4,-5 L4,5 M4,-5 L-4,5 M-4,-5 L-4,-1.5',
    'M0,-5 A4.2,4.2 0 1,0 0,3.4 A4.2,4.2 0 1,0 0,-5 M0,3.4 L0,6',
    'M-4.2,-4.5 L4.2,-4.5 M0,-4.5 A3.4,3.4 0 1,0 0,4.5 A3.4,3.4 0 1,0 0,-4.5',
    'M-4.2,-5 L0,5 L4.2,-5 M-2.8,0 L2.8,0',
    'M-4.2,5 L0,-4.5 L4.2,5 M-3.6,-1.6 L3.6,-1.6 M0,-6.6 L0,-5.8',
    'M0,-4.8 A3.4,3.4 0 1,0 0,2 A3.4,3.4 0 1,0 0,-4.8 M-4,5 L0,2.8 L4,5',
    'M0,-5 L4.4,0 L0,5 L-4.4,0 Z M-3.8,0 L3.8,0',
    'M-3.6,-5 L-3.6,5 M3.6,-5 L3.6,5 M-3.6,-5 L3.6,5',
    'M-4.4,-4.8 L4.4,-4.8 M0,-4.8 A3.6,3.6 0 1,0 0,3.8 A3.6,3.6 0 1,0 0,-4.8',
    'M0,-5 L4.4,0 L0,5 L-4.4,0 Z M-3.8,0 L3.8,0',
    'M-4,-5 L4,5 M4,-5 L-4,5',
    'M-3.5,-5 L-3.5,5 M0.8,-5 L0.8,5 M-3.5,0.5 L0.8,-2.8 M4,-5 L4,5',
  ];

  const LANOTA_TUNE_RUNES = [
    'M0,-5.2 A4.2,4.2 0 1,0 0,3.2 A4.2,4.2 0 1,0 0,-5.2 M-4.2,-5.2 L4.2,-5.2',
    'M0,-5.5 L4.6,0 L0,5.5 L-4.6,0 Z M-4.2,0 L4.2,0',
    'M-4.2,-5.2 L4.2,5.2 M4.2,-5.2 L-4.2,5.2 M-4.2,0 L4.2,0',
    'M-4,-5 L-4,5 L0,1.5 L4,5 L4,-5',
  ];

  const LANOTA_PURIFY_RUNES = [
    'M-3.5,-5.5 L-3.5,5.5 M1.5,-5.5 L1.5,5.5 M-3.5,0 L4,-3.5',
    'M0,-5.4 L4.6,0 L0,5.4 L-4.6,0 Z M-4,0 L4,0',
    'M-4,-4.5 L4,-4.5 M0,-4.5 L0,5.5 M-2.5,5.5 L2.5,5.5',
    'M0,-5 A4,4 0 1,0 0,3 A4,4 0 1,0 0,-5 M0,-2.2 A1.2,1.2 0 1,0 0,0.2 A1.2,1.2 0 1,0 0,-2.2',
    'M-4,-4.8 L4,-4.8 L-4,4.8 L4,4.8',
    'M-3.5,-5 L3.5,-5 L3.5,5 M-3.5,0.5 L3.5,0.5',
  ];

  function platePolar(r, deg) {
    const rad = (deg * Math.PI) / 180;
    return [
      Number((300 + r * Math.sin(rad)).toFixed(1)),
      Number((300 - r * Math.cos(rad)).toFixed(1)),
    ];
  }

  function plateBezelArcD(r, startDeg, endDeg) {
    const [x1, y1] = platePolar(r, startDeg);
    const [x2, y2] = platePolar(r, endDeg);
    const largeArc = Math.abs(endDeg - startDeg) > 180 ? 1 : 0;
    const sweep = endDeg >= startDeg ? 1 : 0;
    return `M${x1},${y1} A${r},${r} 0 ${largeArc},${sweep} ${x2},${y2}`;
  }

  function appendPlateGlyph(parent, x, y, rotDeg, pathD, scale = 1) {
    const g = svgEl('g', {
      transform: `translate(${x.toFixed(1)}, ${y.toFixed(1)}) rotate(${rotDeg.toFixed(1)}) scale(${scale})`,
    });
    g.append(svgEl('path', {
      d: pathD,
      stroke: 'currentColor',
      'stroke-width': '1.35',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    }));
    parent.append(g);
  }

  function buildSharedBezelGroup() {
    const bezel = svgEl('g', {
      stroke: 'currentColor',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });

    // 外圈、表圈内环、明亮判定圆环与内侧细倒角线
    bezel.append(
      svgEl('circle', { cx: '300', cy: '300', r: '297', 'stroke-width': '2.4' }),
      svgEl('circle', { cx: '300', cy: '300', r: '274', 'stroke-width': '1.8' }),
      svgEl('circle', { cx: '300', cy: '300', r: '260', 'stroke-width': '3.2' }),
      svgEl('circle', { cx: '300', cy: '300', r: '256.5', 'stroke-width': '0.9', opacity: '0.58' }),
    );

    // 12 枚等距（每 30°）内指菱形星标指针，穿入判定环至 r=248
    for (let i = 0; i < 12; i += 1) {
      const ptr = svgEl('g', { transform: `rotate(${i * 30} 300 300)` });
      ptr.append(
        svgEl('path', {
          d: 'M300,2 L310.5,9 Q304.2,24 300,52 Q295.8,24 289.5,9 Z',
          'stroke-width': '1.65',
        }),
        svgEl('path', {
          d: 'M300,14 L300,49',
          'stroke-width': '0.8',
          opacity: '0.72',
        }),
        svgEl('path', {
          d: 'M300,6.2 L302.8,10 L300,13.8 L297.2,10 Z',
          fill: 'currentColor',
          stroke: 'none',
          opacity: '0.88',
        }),
      );
      bezel.append(ptr);
    }

    // 12 段各不相同的官方外环星象/符文花纹（顺时针自 11–12 点起）
    const motifs = svgEl('g', { 'stroke-width': '1.35', opacity: '0.92' });

    // 1. 11–12 点 (330°–360°)：升起半日与 11 道放射日光 + 左侧斜交横条
    const [sunX, sunY] = platePolar(274, 344.5);
    const sunG = svgEl('g', { transform: `translate(${sunX}, ${sunY}) rotate(344.5)` });
    sunG.append(
      svgEl('path', { d: 'M-11,0 A11,11 0 0,1 11,0', 'stroke-width': '1.6' }),
      svgEl('path', { d: 'M-16,0 A16,16 0 0,1 16,0', 'stroke-width': '1.1', opacity: '0.82' }),
    );
    for (let k = 0; k < 11; k += 1) {
      const a = ((-78 + k * 15.6) * Math.PI) / 180;
      const sx1 = (16 * Math.sin(a)).toFixed(1);
      const sy1 = (-16 * Math.cos(a)).toFixed(1);
      const len = 22.5 / Math.max(0.35, Math.cos(a * 0.82));
      const sx2 = (Math.min(46, len) * Math.sin(a)).toFixed(1);
      const sy2 = (-Math.min(22, Math.abs(len * Math.cos(a)))).toFixed(1);
      sunG.append(svgEl('line', { x1: sx1, y1: sy1, x2: sx2, y2: sy2, 'stroke-width': '1.25' }));
    }
    motifs.append(sunG);
    motifs.append(
      svgEl('path', { d: plateBezelArcD(282, 331.5, 336.5), 'stroke-width': '1.1' }),
      svgEl('path', { d: plateBezelArcD(289, 331.5, 336.5), 'stroke-width': '1.1' }),
    );

    // 2. 12–1 点 (0°–30°)：纤细 Lanota 钩状符文
    const [m2x, m2y] = platePolar(285.5, 14.5);
    appendPlateGlyph(motifs, m2x, m2y, 14.5, 'M-4,-5 L3.5,-5 L-3.5,3 L4,5 M0,-7.5 L0,-6.8', 0.95);

    // 3. 1–2 点 (30°–60°)：中央双环星月 + 两侧交错编织网格与星点
    const [m3x, m3y] = platePolar(285.5, 45);
    motifs.append(
      svgEl('circle', { cx: m3x, cy: m3y, r: '8.2', 'stroke-width': '1.5' }),
      svgEl('circle', { cx: m3x, cy: m3y, r: '5.1', 'stroke-width': '1.0' }),
    );
    for (const dDot of [41.2, 42.3, 47.7, 48.8]) {
      const [dx, dy] = platePolar(285.5, dDot);
      motifs.append(svgEl('circle', { cx: dx, cy: dy, r: '1.1', fill: 'currentColor', stroke: 'none' }));
    }
    for (const [a0, a1] of [[32.5, 40.2], [49.8, 57.5]]) {
      motifs.append(
        svgEl('path', { d: plateBezelArcD(280.5, a0, a1), 'stroke-width': '1.15' }),
        svgEl('path', { d: plateBezelArcD(290.5, a0, a1), 'stroke-width': '1.15' }),
      );
      for (let s = 0; s < 3; s += 1) {
        const degA = a0 + 1.1 + s * 2.2;
        const [p1x, p1y] = platePolar(276.5, degA);
        const [p2x, p2y] = platePolar(294.5, degA + 1.8);
        motifs.append(svgEl('line', { x1: p1x, y1: p1y, x2: p2x, y2: p2y, 'stroke-width': '1.15' }));
      }
    }

    // 4. 2–3 点 (60°–90°)：水平中分菱形符文
    const [m4x, m4y] = platePolar(285.5, 75);
    appendPlateGlyph(motifs, m4x, m4y, 75, 'M0,-6.5 L5.5,0 L0,6.5 L-5.5,0 Z M-5.5,0 L5.5,0', 1);

    // 5. 3–4 点 (90°–120°)：八芒星芒 + 两侧四芒小星 + 双轨梯格
    const [m5x, m5y] = platePolar(285.5, 105);
    const starG = svgEl('g', { transform: `translate(${m5x}, ${m5y}) rotate(105)` });
    starG.append(svgEl('path', {
      d: 'M0,-8 L1.8,-2.2 L7.5,-3 L2.6,0.4 L7.5,3.8 L1.8,2.4 L0,8 L-1.8,2.4 L-7.5,3.8 L-2.6,0.4 L-7.5,-3 L-1.8,-2.2 Z',
      'stroke-width': '1.2',
    }));
    motifs.append(starG);
    for (const dSp of [99.8, 110.2]) {
      const [sx, sy] = platePolar(285.5, dSp);
      appendPlateGlyph(motifs, sx, sy, dSp, 'M0,-4.2 L0,4.2 M-4.2,0 L4.2,0', 0.9);
    }
    for (const [a0, a1] of [[92.2, 97.6], [112.4, 117.8]]) {
      motifs.append(
        svgEl('path', { d: plateBezelArcD(281.5, a0, a1), 'stroke-width': '1.2' }),
        svgEl('path', { d: plateBezelArcD(289.5, a0, a1), 'stroke-width': '1.2' }),
      );
      for (let s = 0; s < 3; s += 1) {
        const degR = a0 + 0.9 + s * 1.8;
        const [r1x, r1y] = platePolar(276.5, degR);
        const [r2x, r2y] = platePolar(294.5, degR);
        motifs.append(svgEl('line', { x1: r1x, y1: r1y, x2: r2x, y2: r2y, 'stroke-width': '1.15' }));
      }
    }

    // 6. 4–5 点 (120°–150°)：空心圆月环
    const [m6x, m6y] = platePolar(285.5, 135);
    motifs.append(svgEl('circle', { cx: m6x, cy: m6y, r: '7.4', 'stroke-width': '1.5' }));

    // 7. 5–6 点 (150°–180°)：羽状斜梳曲线过渡为三道流波纹
    for (let s = 0; s < 8; s += 1) {
      const d1 = 152.5 + s * 1.75;
      const [x1, y1] = platePolar(276, d1);
      const [cx, cy] = platePolar(286, d1 + 2.2);
      const [x2, y2] = platePolar(295, d1 + 4.4);
      motifs.append(svgEl('path', { d: `M${x1},${y1} Q${cx},${cy} ${x2},${y2}`, 'stroke-width': '1.25' }));
    }
    for (const [rw, dStart, dEnd] of [[280, 166.5, 178], [285.5, 168, 178.5], [291, 169.5, 178]]) {
      motifs.append(svgEl('path', { d: plateBezelArcD(rw, dStart, dEnd), 'stroke-width': '1.2' }));
    }

    // 8. 6–7 点 (180°–210°)：中分菱形符文
    const [m8x, m8y] = platePolar(285.5, 194.5);
    appendPlateGlyph(motifs, m8x, m8y, 194.5, 'M0,-6.5 L5.5,0 L0,6.5 L-5.5,0 Z M-5.5,0 L5.5,0', 1);

    // 9. 7–8 点 (210°–240°)：流云卷波 + 11 道细斜刻度齿
    motifs.append(
      svgEl('path', { d: plateBezelArcD(291.5, 212, 224.5), 'stroke-width': '1.35' }),
      svgEl('path', { d: plateBezelArcD(286, 213.5, 226), 'stroke-width': '1.35' }),
      svgEl('path', { d: plateBezelArcD(280.5, 215, 223.5), 'stroke-width': '1.25' }),
    );
    for (let s = 0; s < 11; s += 1) {
      const d1 = 227 + s * 1.02;
      const [x1, y1] = platePolar(275.5, d1);
      const [x2, y2] = platePolar(284.5, d1 + 1.1);
      motifs.append(svgEl('line', { x1, y1, x2, y2, 'stroke-width': '1.1' }));
    }

    // 10. 8–9 点 (240°–270°)：双纵轨与双横杠记号
    motifs.append(
      svgEl('path', { d: plateBezelArcD(281, 250, 259), 'stroke-width': '1.05', opacity: '0.78' }),
      svgEl('path', { d: plateBezelArcD(290, 250, 259), 'stroke-width': '1.05', opacity: '0.78' }),
    );
    for (const dBar of [253.2, 255.8]) {
      const [b1x, b1y] = platePolar(276, dBar);
      const [b2x, b2y] = platePolar(295, dBar);
      motifs.append(svgEl('line', { x1: b1x, y1: b1y, x2: b2x, y2: b2y, 'stroke-width': '1.4' }));
    }

    // 11. 9–10 点 (270°–300°)：三道平行轨线 + 三组星历折枝符文
    for (const rr of [279, 285.5, 291.5]) {
      motifs.append(svgEl('path', { d: plateBezelArcD(rr, 272.2, 281.5), 'stroke-width': '1.2' }));
    }
    const [m11ax, m11ay] = platePolar(285.5, 285.5);
    const [m11bx, m11by] = platePolar(285.5, 291.5);
    const [m11cx, m11cy] = platePolar(285.5, 296.5);
    appendPlateGlyph(motifs, m11ax, m11ay, 285.5, 'M-4,-5 L4,5 M0,-5 L0,5 M-4,0 L3,-3', 0.95);
    appendPlateGlyph(motifs, m11bx, m11by, 291.5, 'M-3.5,-5 L3.5,-5 L-2,5 M-4,0 L4,0', 0.95);
    appendPlateGlyph(motifs, m11cx, m11cy, 296.5, 'M-4,-4 L4,-4 M-2,-4 L3,5 M-4,2 L2,2', 0.9);

    // 12. 10–11 点 (300°–330°)：折线 W/M 符文
    const [m12x, m12y] = platePolar(285.5, 314.5);
    appendPlateGlyph(motifs, m12x, m12y, 314.5, 'M-5,-4 L-2.5,5 L0,-1 L2.5,5 L5,-4', 0.95);

    bezel.append(motifs);
    return bezel;
  }

  function buildSharedHubGroup() {
    const hub = svgEl('g', {
      stroke: 'currentColor',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
    });

    // 16 齿等距梯形中央齿轮轮廓（每 22.5° 一齿，0°/90°/180°/270° 正中对齐）
    const gearPts = [];
    for (let i = 0; i < 16; i += 1) {
      const base = i * 22.5;
      gearPts.push(
        platePolar(46, base - 6.0),
        platePolar(53, base - 4.7),
        platePolar(53, base + 4.7),
        platePolar(46, base + 6.0),
      );
    }
    const gearD = gearPts
      .map(([x, y], idx) => `${idx === 0 ? 'M' : 'L'}${x},${y}`)
      .join(' ') + ' Z';

    hub.append(
      svgEl('path', { d: gearD, 'stroke-width': '2.1' }),
      svgEl('circle', { cx: '300', cy: '300', r: '42.5', 'stroke-width': '1.45' }),
      svgEl('circle', { cx: '300', cy: '300', r: '37.5', 'stroke-width': '1.1', opacity: '0.78' }),
      // 中央手写体 Z 徽记与上下双点
      svgEl('path', {
        d: 'M286.5,291.5 C287.2,281.5 299.5,281.2 312.5,285.2 L287.5,314.8 C300.5,318.8 312.8,318.5 313.5,308.5',
        'stroke-width': '2.35',
      }),
      svgEl('circle', { cx: '300', cy: '274.2', r: '2.1', fill: 'currentColor', stroke: 'none' }),
      svgEl('circle', { cx: '300', cy: '325.8', r: '2.1', fill: 'currentColor', stroke: 'none' }),
    );
    return hub;
  }

  function appendTuneInterior(interior) {
    // 1:1 调律蓝盘 (Tune) 内部天文星盘弧线（全几何圆弧，精确相交于 10 点位与左上行星圆）
    const arcs = [
      // A. 左上行星圆 + 细内伴线
      { tag: 'circle', attrs: { cx: '131', cy: '223', r: '78.5', 'stroke-width': '2.7' } },
      { tag: 'circle', attrs: { cx: '131', cy: '223', r: '75.3', 'stroke-width': '0.9', opacity: '0.52' } },
      // B. 偏心行星外光环圆
      { tag: 'circle', attrs: { cx: '149.5', cy: '234.4', r: '101', 'stroke-width': '2.35' } },
      // C. 右上至左下宏大扫弧（顶部 393.3,58.9 -> 左上行星圆 186.5,278.5）+ 细伴线
      { tag: 'path', attrs: { d: 'M393.3,58.9 A240.8,240.8 0 0,1 186.5,278.5', 'stroke-width': '2.6' } },
      { tag: 'path', attrs: { d: 'M390.2,58.1 A237.6,237.6 0 0,1 184.4,275.8', 'stroke-width': '0.9', opacity: '0.52' } },
      // D. 左上竖弧（顶部 212.7,56.7 -> 行星圆 184.8,165.8）
      { tag: 'path', attrs: { d: 'M212.7,56.7 A92.9,92.9 0 0,1 184.8,165.8', 'stroke-width': '2.2' } },
      // E. 左上斜切短弧（132.0,103.6 -> 147.4,146.2）
      { tag: 'path', attrs: { d: 'M132.0,103.6 A45.7,45.7 0 0,1 147.4,146.2', 'stroke-width': '2.0' } },
      // F. 宏大下天际扫弧（右缘 551.6,240.5 绕过轴心下方 -> 行星圆 133.3,301.5）+ 细伴线
      { tag: 'path', attrs: { d: 'M551.6,240.5 A250.2,250.2 0 0,1 133.3,301.5', 'stroke-width': '2.7' } },
      { tag: 'path', attrs: { d: 'M548.8,238.4 A247.0,247.0 0 0,1 135.4,299.1', 'stroke-width': '0.9', opacity: '0.52' } },
      // G. 左下符文带扫弧（下缘 288.5,558.2 -> 行星圆 99.3,294.8）
      { tag: 'path', attrs: { d: 'M288.5,558.2 A364.2,364.2 0 0,1 99.3,294.8', 'stroke-width': '2.25' } },
      // H. 左侧八点半月牙斜切弧（外环 67.5,291 -> 左缘 45.5,340）
      { tag: 'path', attrs: { d: 'M67.5,291 A95,95 0 0,0 45.5,340', 'stroke-width': '2.0' } },
    ];
    for (const item of arcs) {
      interior.append(svgEl(item.tag, item.attrs));
    }

    // 12 枚沿左下 G 弧排列的 Notalium Tuner 铭文
    const runeAngles = [160.2, 157.3, 154.5, 151.6, 148.8, 145.9, 143.1, 140.2, 136.0, 133.1, 130.2, 127.3];
    const runeGroup = svgEl('g', { opacity: '0.88' });
    runeAngles.forEach((deg, idx) => {
      const rad = (deg * Math.PI) / 180;
      const gx = 458.8 + 347 * Math.cos(rad);
      const gy = 236.3 + 347 * Math.sin(rad);
      appendPlateGlyph(runeGroup, gx, gy, deg - 90, LANOTA_NOTALIUM_RUNES[idx], 1.05);
    });

    // 4 枚沿右下 F 弧上方排列的 Tune 铭文
    [52.5, 46.2, 40.0, 33.8].forEach((deg, idx) => {
      const rad = (deg * Math.PI) / 180;
      const gx = 323.1 + 232 * Math.cos(rad);
      const gy = 138.5 + 232 * Math.sin(rad);
      appendPlateGlyph(runeGroup, gx, gy, deg - 90, LANOTA_TUNE_RUNES[idx], 1.25);
    });
    interior.append(runeGroup);

    // 稀疏星尘点缀（保持纯线条极简质感）
    const stars = [
      [112, 198, 2.0], [148, 178, 1.5], [164, 232, 1.8], [92, 248, 1.4], [126, 268, 2.1],
      [352, 212, 1.9], [386, 244, 2.2], [412, 268, 1.5], [374, 276, 1.6], [426, 214, 1.9],
      [458, 192, 1.4], [398, 176, 1.7], [344, 332, 1.8], [262, 344, 1.5], [408, 424, 1.9],
      [318, 456, 2.1], [236, 444, 1.4], [462, 386, 1.7], [308, 152, 1.6], [266, 118, 1.5],
    ];
    for (const [sx, sy, sr] of stars) {
      interior.append(svgEl('circle', {
        cx: sx, cy: sy, r: sr, fill: 'currentColor', stroke: 'none', opacity: '0.46',
      }));
    }
  }

  function addPurifyBeam(parent, x1, y1, x2, y2, halfGap, strokeW = 1.45) {
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy) || 1;
    const nx = (-dy / len) * halfGap;
    const ny = (dx / len) * halfGap;
    parent.append(
      svgEl('line', {
        x1: (x1 + nx).toFixed(1),
        y1: (y1 + ny).toFixed(1),
        x2: (x2 + nx).toFixed(1),
        y2: (y2 + ny).toFixed(1),
        'stroke-width': strokeW,
      }),
      svgEl('line', {
        x1: (x1 - nx).toFixed(1),
        y1: (y1 - ny).toFixed(1),
        x2: (x2 - nx).toFixed(1),
        y2: (y2 - ny).toFixed(1),
        'stroke-width': strokeW,
      }),
    );
  }

  function appendPurifyInterior(interior) {
    // 1:1 净化红盘 (Purify) 内部不对称五芒星射线与双线几何切面
    const beams = [
      // 1. 贯穿右侧的陡立主脊线 V_top -> V_br
      [374, 52, 437, 519, 1.75, 1.45],
      // 2. 上方红三角外斜边 + 主星斜边
      [356, 48, 228, 190, 1.4, 1.35],
      [374, 52, 245, 195, 1.3, 1.3],
      // 3. 贯通左右的主横斜射线 V_ul -> 右缘
      [81, 159, 556, 281, 1.75, 1.45],
      // 4. 左上深绯红剑刃斜边 + 左侧伴行双线
      [81, 159, 236, 344, 1.6, 1.4],
      [66, 169, 219, 355, 1.2, 1.25],
      // 5. 贯通左下至右上的斜穿中心大射线 V_bl -> V_ru
      [93, 456, 514, 153, 1.75, 1.45],
      // 6. 下方托起 12 符文的斜横弦线 V_bl -> 右主脊
      [93, 456, 416, 389, 1.65, 1.4],
      // 7. 右上浅金楔块上界线
      [386, 126, 514, 153, 1.4, 1.35],
      // 8. 右侧双层斜切棱面
      [466, 188, 556, 281, 1.4, 1.35],
      [483, 175, 557, 250, 1.2, 1.25],
      // 9. 右下竖向棱片主边
      [501, 267, 437, 519, 1.5, 1.35],
    ];
    for (const [x1, y1, x2, y2, gap, sw] of beams) {
      addPurifyBeam(interior, x1, y1, x2, y2, gap, sw);
    }

    // 内部嵌套细折线（红三角内嵌线、右上窄片细线、右下内嵌红刃线）
    const fineLines = [
      [377, 74, 256, 198],
      [500, 163, 556, 218],
      [481, 262, 431, 474],
    ];
    for (const [x1, y1, x2, y2] of fineLines) {
      interior.append(svgEl('line', {
        x1, y1, x2, y2, 'stroke-width': '1.35', opacity: '0.84',
      }));
    }

    // 12 枚沿下方 6 号弦线外侧排布的直线 Notalium Tuner 铭文（倾角 -11.7°）
    const runeGroup = svgEl('g', { opacity: '0.88' });
    const bottomSlots = [0, 1, 2, 3, 4, 5, 6, 7, 8.6, 9.6, 10.6, 11.6];
    bottomSlots.forEach((slot, idx) => {
      const t = slot / 11.6;
      const gx = 196 + (404 - 196) * t;
      const gy = 449 + (406 - 449) * t;
      appendPlateGlyph(runeGroup, gx, gy, -11.7, LANOTA_NOTALIUM_RUNES[idx], 1.05);
    });

    // 6 枚沿左上深绯红刃内侧排布的直线 Purify 铭文（倾角 50°）
    LANOTA_PURIFY_RUNES.forEach((glyph, idx) => {
      const t = idx / 5;
      const gx = 156 + (240 - 156) * t;
      const gy = 214 + (314 - 214) * t;
      appendPlateGlyph(runeGroup, gx, gy, 50, glyph, 1.12);
    });
    interior.append(runeGroup);

    // 稀疏星尘噪点
    const flecks = [
      [152, 344, 1.8], [192, 376, 1.5], [278, 478, 2.0], [336, 466, 1.6], [386, 496, 1.8],
      [226, 114, 1.9], [278, 96, 1.6], [332, 168, 1.5], [358, 206, 1.8], [452, 232, 1.5],
      [428, 346, 1.9], [508, 368, 1.6], [116, 272, 1.7], [148, 412, 1.5], [254, 498, 1.4],
    ];
    for (const [fx, fy, fr] of flecks) {
      interior.append(svgEl('circle', {
        cx: fx, cy: fy, r: fr, fill: 'currentColor', stroke: 'none', opacity: '0.42',
      }));
    }
  }

  function createTunerPlateSvg(plateKey, extraClass) {
    gradientCounter += 1;
    const clipId = `ln-plate-clip-${plateKey}-${gradientCounter}`;
    const maskId = `ln-plate-mask-${plateKey}-${gradientCounter}`;
    const svg = svgEl('svg', {
      class: `ln-atmo-ring ${extraClass}`,
      viewBox: '0 0 600 600',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });
    svg.dataset.lnPlate = plateKey;

    const defs = svgEl('defs');
    const clip = svgEl('clipPath', { id: clipId });
    clip.append(svgEl('circle', { cx: '300', cy: '300', r: '258.5' }));
    const mask = svgEl('mask', { id: maskId });
    mask.append(
      svgEl('rect', { x: '0', y: '0', width: '600', height: '600', fill: '#ffffff' }),
      svgEl('circle', { cx: '300', cy: '300', r: '52.5', fill: '#000000' }),
    );
    defs.append(clip, mask);
    svg.append(defs);

    const interior = svgEl('g', {
      stroke: 'currentColor',
      'stroke-linecap': 'round',
      'stroke-linejoin': 'round',
      fill: 'none',
      'clip-path': `url(#${clipId})`,
      mask: `url(#${maskId})`,
    });
    if (plateKey === 'tune') {
      appendTuneInterior(interior);
    } else {
      appendPurifyInterior(interior);
    }

    svg.append(interior, buildSharedBezelGroup(), buildSharedHubGroup());
    return svg;
  }

  // ===== 背景星盘刻环（白天 1:1 Tune 蓝盘 / 夜晚 1:1 Purify 红盘线条勾勒）与飘浮晶矿层 =====
  function buildAtmosphere() {
    const layer = document.createElement('div');
    layer.className = 'ln-atmosphere';
    layer.setAttribute('aria-hidden', 'true');

    layer.append(
      createTunerPlateSvg('tune', 'ln-atmo-ring-tr'),
      createTunerPlateSvg('tune', 'ln-atmo-ring-bl'),
      createTunerPlateSvg('purify', 'ln-atmo-ring-tr'),
      createTunerPlateSvg('purify', 'ln-atmo-ring-bl'),
    );

    for (const item of ATMO_SHARDS) {
      const shard = svgEl('svg', {
        class: 'ln-atmo-shard',
        viewBox: '0 0 20 28',
        fill: 'none',
        'aria-hidden': 'true',
        focusable: 'false',
      });
      shard.dataset.lnShard = item.shard;
      shard.style.setProperty('--ln-x', item.x);
      shard.style.setProperty('--ln-s', item.s);
      shard.style.setProperty('--ln-dur', item.dur);
      shard.style.setProperty('--ln-delay', item.delay);
      shard.style.setProperty('--ln-dx', item.dx);
      shard.append(
        svgEl('polygon', {
          points: '10,1 18,8 17,20 10,27 3,20 2,8',
          fill: 'currentColor',
        }),
        svgEl('path', {
          d: 'M10,2 L10,26 M2.5,8.5 L10,11.5 L17.5,8.5',
          stroke: '#ffffff',
          'stroke-opacity': '0.35',
          'stroke-width': '0.7',
        }),
      );
      layer.append(shard);
    }

    return layer;
  }

  // ===== 1:1 Lanota Harmony!! 点击爆发画布引擎 =====
  function ensureHarmonyCanvasSize() {
    if (!harmonyCanvas) return;
    const width = Math.max(1, window.innerWidth || document.documentElement.clientWidth || 1);
    const height = Math.max(1, window.innerHeight || document.documentElement.clientHeight || 1);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (width === harmonyWidth && height === harmonyHeight && dpr === harmonyDpr) return;
    harmonyWidth = width;
    harmonyHeight = height;
    harmonyDpr = dpr;
    harmonyCanvas.width = Math.round(width * dpr);
    harmonyCanvas.height = Math.round(height * dpr);
    if (harmonyCtx) {
      harmonyCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
  }

  function showHarmonyPopover() {
    if (!harmonyCanvas?.isConnected || typeof harmonyCanvas.showPopover !== 'function') return;
    try {
      const open = harmonyCanvas.matches(':popover-open');
      if (open && document.querySelector('dialog:modal')) {
        harmonyCanvas.hidePopover();
        harmonyCanvas.showPopover();
      } else if (!open) {
        harmonyCanvas.showPopover();
      }
    } catch {
      // Ignore environments where Popover API is unavailable or restricted.
    }
  }

  function hideHarmonyPopover() {
    if (!harmonyCanvas || typeof harmonyCanvas.hidePopover !== 'function') return;
    try {
      if (harmonyCanvas.matches(':popover-open')) {
        harmonyCanvas.hidePopover();
      }
    } catch {
      // Ignore already-closed or detached popover during teardown.
    }
  }

  function clearHarmony() {
    if (harmonyRaf !== null) {
      cancelAnimationFrame(harmonyRaf);
      harmonyRaf = null;
    }
    harmonyBursts = [];
    if (harmonyCtx && harmonyCanvas) {
      harmonyCtx.clearRect(0, 0, harmonyWidth, harmonyHeight);
    }
    if (harmonyCanvas) {
      delete harmonyCanvas.dataset.lnHarmonyActive;
      hideHarmonyPopover();
    }
  }

  function drawHarmonyFrame(now) {
    if (!harmonyCtx) return false;
    harmonyCtx.clearRect(0, 0, harmonyWidth, harmonyHeight);
    const alive = [];

    for (let idx = 0; idx < harmonyBursts.length; idx += 1) {
      const b = harmonyBursts[idx];
      const elapsed = Math.max(0, now - b.start);
      const t = Math.min(1, elapsed / b.duration);
      if (t >= 1) continue;
      alive.push(b);

      const easeOut = 1 - (1 - t) ** 3;
      const fade = t < 0.25 ? 1 : 1 - (t - 0.25) / 0.75;

      harmonyCtx.save();
      harmonyCtx.translate(b.x, b.y);

      // 1. 金琥珀至橘红暖色辉光烟雾
      for (let i = 0; i < b.puffs.length; i += 1) {
        const pf = b.puffs[i];
        const px = Math.cos(pf.ang) * (pf.dist * (0.4 + easeOut * 1.4));
        const py = Math.sin(pf.ang) * (pf.dist * (0.4 + easeOut * 1.4));
        const pr = pf.rad * (0.7 + easeOut * 1.15);
        const g = harmonyCtx.createRadialGradient(px, py, 0, px, py, pr);
        const a = fade * 0.42;
        if (pf.warmRed) {
          g.addColorStop(0, `rgba(255, 198, 92, ${(a * 1.15).toFixed(3)})`);
          g.addColorStop(0.55, `rgba(235, 92, 36, ${(a * 0.8).toFixed(3)})`);
          g.addColorStop(1, 'rgba(220, 60, 20, 0)');
        } else {
          g.addColorStop(0, `rgba(255, 240, 175, ${(a * 1.2).toFixed(3)})`);
          g.addColorStop(0.55, `rgba(255, 162, 46, ${(a * 0.75).toFixed(3)})`);
          g.addColorStop(1, 'rgba(245, 120, 20, 0)');
        }
        harmonyCtx.fillStyle = g;
        harmonyCtx.beginPath();
        harmonyCtx.arc(px, py, pr, 0, Math.PI * 2);
        harmonyCtx.fill();
      }

      // 2. 中心白金核心闪光 + 白色十字星芒
      if (t < 0.48) {
        const ft = 1 - t / 0.48;
        const coreR = 26 * (0.5 + (1 - ft) * 0.6);
        const cg = harmonyCtx.createRadialGradient(0, 0, 0, 0, 0, coreR);
        cg.addColorStop(0, `rgba(255, 255, 255, ${(ft * 0.95).toFixed(3)})`);
        cg.addColorStop(0.45, `rgba(255, 218, 120, ${(ft * 0.65).toFixed(3)})`);
        cg.addColorStop(1, 'rgba(255, 150, 40, 0)');
        harmonyCtx.fillStyle = cg;
        harmonyCtx.beginPath();
        harmonyCtx.arc(0, 0, coreR, 0, Math.PI * 2);
        harmonyCtx.fill();

        const arm = 22 * (0.4 + (1 - ft) * 0.9);
        harmonyCtx.strokeStyle = `rgba(255, 252, 232, ${(ft * 0.92).toFixed(3)})`;
        harmonyCtx.lineWidth = Math.max(0.6, 1.6 * ft);
        harmonyCtx.beginPath();
        harmonyCtx.moveTo(-arm, 0);
        harmonyCtx.lineTo(arm, 0);
        harmonyCtx.moveTo(0, -arm);
        harmonyCtx.lineTo(0, arm);
        harmonyCtx.stroke();
      }

      // 3. 暖金光晕白色扩散外环 + 琥珀内环
      const ringR = 10 + easeOut * 44;
      harmonyCtx.save();
      harmonyCtx.shadowColor = 'rgba(255, 174, 56, 0.92)';
      harmonyCtx.shadowBlur = 10;
      harmonyCtx.strokeStyle = `rgba(255, 252, 240, ${(fade * 0.95).toFixed(3)})`;
      harmonyCtx.lineWidth = Math.max(0.9, 2.5 * (1 - t * 0.65));
      harmonyCtx.beginPath();
      harmonyCtx.arc(0, 0, ringR, 0, Math.PI * 2);
      harmonyCtx.stroke();
      harmonyCtx.restore();

      const ringR2 = 6 + easeOut * 30;
      harmonyCtx.strokeStyle = `rgba(255, 198, 86, ${(fade * 0.65).toFixed(3)})`;
      harmonyCtx.lineWidth = 1.2;
      harmonyCtx.beginPath();
      harmonyCtx.arc(0, 0, ringR2, 0, Math.PI * 2);
      harmonyCtx.stroke();

      // 4. 散射白金星尘微粒
      for (let i = 0; i < b.sparks.length; i += 1) {
        const sp = b.sparks[i];
        const d = sp.dist + easeOut * sp.speed * 18;
        const sx = Math.cos(sp.ang) * d;
        const sy = Math.sin(sp.ang) * d;
        const sr = sp.size * (1 - t * 0.5);
        harmonyCtx.fillStyle = sp.gold
          ? `rgba(255, 210, 96, ${(fade * 0.95).toFixed(3)})`
          : `rgba(255, 255, 255, ${(fade * 0.95).toFixed(3)})`;
        harmonyCtx.beginPath();
        harmonyCtx.arc(sx, sy, Math.max(0.6, sr), 0, Math.PI * 2);
        harmonyCtx.fill();
      }

      // 5. 暖金衬线 Harmony!! 浮字
      if (b.showText) {
        const ty = -14 - easeOut * 22;
        const scale = t < 0.16
          ? 0.78 + (t / 0.16) * 0.28
          : 1.06 - ((t - 0.16) / 0.84) * 0.08;
        harmonyCtx.save();
        harmonyCtx.translate(0, ty);
        harmonyCtx.scale(scale, scale);
        harmonyCtx.font = '700 16px "Palatino Linotype", "Book Antiqua", Georgia, serif';
        harmonyCtx.textAlign = 'center';
        harmonyCtx.textBaseline = 'middle';
        harmonyCtx.lineJoin = 'round';
        harmonyCtx.lineWidth = 3.2;
        harmonyCtx.strokeStyle = `rgba(92, 34, 6, ${(fade * 0.92).toFixed(3)})`;
        harmonyCtx.strokeText('Harmony!!', 0, 0);
        harmonyCtx.shadowColor = 'rgba(255, 154, 34, 0.95)';
        harmonyCtx.shadowBlur = 9;
        harmonyCtx.fillStyle = `rgba(255, 232, 148, ${fade.toFixed(3)})`;
        harmonyCtx.fillText('Harmony!!', 0, 0);
        harmonyCtx.restore();
      }

      harmonyCtx.restore();
    }

    harmonyBursts = alive;
    return harmonyBursts.length > 0;
  }

  function tickHarmony(now) {
    if (!isMotionActive()) {
      clearHarmony();
      return;
    }
    const active = drawHarmonyFrame(now);
    if (active) {
      harmonyRaf = requestAnimationFrame(tickHarmony);
    } else {
      harmonyRaf = null;
      if (harmonyCanvas) {
        delete harmonyCanvas.dataset.lnHarmonyActive;
        hideHarmonyPopover();
      }
    }
  }

  function spawnHarmonyBurst(x, y, showText = true) {
    if (!isMotionActive() || !harmonyCanvas || !harmonyCtx) return;
    ensureHarmonyCanvasSize();
    while (harmonyBursts.length >= MAX_HARMONY_BURSTS) {
      harmonyBursts.shift();
    }

    const sparks = [];
    const sparkCount = 16;
    for (let i = 0; i < sparkCount; i += 1) {
      const ang = (i * Math.PI * 2) / sparkCount + (Math.random() - 0.5) * 0.35;
      const speed = 1.4 + Math.random() * 2.8;
      sparks.push({
        ang,
        dist: 4 + Math.random() * 6,
        speed,
        size: 1.2 + Math.random() * 2.2,
        gold: Math.random() > 0.42,
      });
    }

    const puffs = [];
    for (let i = 0; i < 6; i += 1) {
      const ang = (i * Math.PI * 2) / 6 + (Math.random() - 0.5) * 0.4;
      puffs.push({
        ang,
        dist: 8 + Math.random() * 14,
        rad: 10 + Math.random() * 10,
        warmRed: i % 2 === 0,
      });
    }

    const now = performance.now();
    const scale = Math.max(0.25, getMotionScale());
    harmonyBursts.push({
      x,
      y,
      start: now,
      duration: Math.round(HARMONY_BASE_DURATION_MS * scale),
      showText,
      sparks,
      puffs,
    });

    showHarmonyPopover();
    harmonyCanvas.dataset.lnHarmonyActive = 'true';
    drawHarmonyFrame(now);
    if (harmonyRaf === null) {
      harmonyRaf = requestAnimationFrame(tickHarmony);
    }
  }

  function isDisabledControl(target) {
    const control = target.closest('button, input, select, textarea, [aria-disabled="true"]');
    if (!control) return false;
    if ('disabled' in control && control.disabled) return true;
    if (control.getAttribute('aria-disabled') === 'true') return true;
    try {
      if (control.matches(':disabled')) return true;
    } catch {
      // Ignore environments without :disabled selector support.
    }
    return false;
  }

  function onDocumentClick(event) {
    if (!mounted) return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target || isDisabledControl(target)) return;

    let x = event.clientX;
    let y = event.clientY;
    if ((!x && !y) || !Number.isFinite(x) || !Number.isFinite(y)) {
      const rect = target.getBoundingClientRect();
      x = rect.left + rect.width / 2;
      y = rect.top + rect.height / 2;
    }
    spawnHarmonyBurst(x, y, true);
  }

  function onWindowResize() {
    if (!mounted || !harmonyBursts.length) return;
    ensureHarmonyCanvasSize();
    drawHarmonyFrame(performance.now());
  }

  function onVisibilityChange() {
    if (!mounted) return;
    if (document.hidden) clearHarmony();
  }

  function onMotionChange() {
    if (!mounted) return;
    if (!isMotionActive()) clearHarmony();
  }

  // ===== 仪表盘 4 张状态卡音矿装饰（绝不改动原卡任何文案） =====
  function decorateStatusCards() {
    const cards = document.querySelectorAll('#status-cards .card');
    cards.forEach((card, index) => {
      const spec = CARD_CRYSTALS[index % CARD_CRYSTALS.length];
      const existing = card.querySelector('.ln-card-crystal');
      if (existing) {
        if (existing.dataset.lnCrystal === spec.key) return;
        existing.remove();
      }
      const medallion = document.createElement('span');
      medallion.className = 'ln-card-crystal';
      medallion.dataset.lnCrystal = spec.key;
      medallion.setAttribute('aria-hidden', 'true');
      medallion.append(createCrystalSvg(spec, 20, 26));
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

  // ===== #connection 调律态文案与属性同步（仅已连接态显示 调律中 / Tuning） =====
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

  function isLanotaTuningText(text) {
    return text === COPY.connectionTuning['zh-CN'] || text === COPY.connectionTuning['en-US'];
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
    const targetTuning = textOf('connectionTuning');

    if (isHostConnectedText(raw)) {
      savedConnectedText = raw;
      appliedConnectionOverride = true;
      connectionSource.dataset.lnState = 'connected';
      writeConnectionText(targetTuning);
      return;
    }

    if (appliedConnectionOverride && isLanotaTuningText(raw)) {
      savedConnectedText = localizedConnectedOriginal();
      connectionSource.dataset.lnState = 'connected';
      writeConnectionText(targetTuning);
      return;
    }

    appliedConnectionOverride = false;
    connectionSource.dataset.lnState = detectNonConnectedState(raw);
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
    if (!isMotionActive()) clearHarmony();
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
    clearHarmony();

    cardObserver?.disconnect();
    cardObserver = null;
    connectionObserver?.disconnect();
    connectionObserver = null;

    if (connectionSource) {
      const currentText = (connectionSource.textContent || '').trim();
      if (appliedConnectionOverride && isLanotaTuningText(currentText)) {
        connectionSource.textContent = localizedConnectedOriginal() || savedConnectedText || '已连接';
      }
      delete connectionSource.dataset.lnState;
    }
    connectionSource = null;
    suppressConnectionMutation = false;
    appliedConnectionOverride = false;
    savedConnectedText = '';

    document.removeEventListener('click', onDocumentClick, true);
    document.removeEventListener('visibilitychange', onVisibilityChange);
    window.removeEventListener('resize', onWindowResize);
    window.removeEventListener('olivos:theme-applied', onThemeApplied);
    window.removeEventListener('olivos:language-changed', onLanguageChanged);
    motionMedia?.removeEventListener?.('change', onMotionChange);
    motionMedia = null;

    atmosphere?.remove();
    harmonyCanvas?.remove();
    sidebarCrest?.remove();
    loginCrest?.remove();
    document.querySelectorAll(
      '.ln-card-crystal, .ln-crest, .ln-login-crest, .ln-atmosphere, .ln-harmony-canvas',
    ).forEach((node) => node.remove());

    atmosphere = null;
    harmonyCanvas = null;
    harmonyCtx = null;
    harmonyWidth = 0;
    harmonyHeight = 0;
    harmonyDpr = 1;
    sidebarCrest = null;
    loginCrest = null;
    currentContext = null;
  }

  return {
    mount(context) {
      if (mounted) unmount();
      if (!context?.body || isPluginIframeDocument()) return;

      mounted = true;
      currentContext = context;
      motionMedia = typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : null;
      motionMedia?.addEventListener?.('change', onMotionChange);

      atmosphere = buildAtmosphere();
      context.body.prepend(atmosphere);

      harmonyCanvas = document.createElement('canvas');
      harmonyCanvas.className = 'ln-harmony-canvas';
      harmonyCanvas.setAttribute('aria-hidden', 'true');
      if (typeof harmonyCanvas.showPopover === 'function') {
        harmonyCanvas.setAttribute('popover', 'manual');
      }
      harmonyCtx = harmonyCanvas.getContext?.('2d') || null;
      context.body.append(harmonyCanvas);

      const sidebarBrand = document.querySelector('#sidebar .brand');
      if (sidebarBrand) {
        sidebarCrest = createCrestMedallion('', 22);
        sidebarBrand.append(sidebarCrest);
      }

      const loginBrand = document.querySelector('#login .brand');
      if (loginBrand) {
        loginCrest = createCrestMedallion('ln-login-crest', 28);
        loginBrand.append(loginCrest);
      }

      observeConnection();
      observeStatusCards();

      document.addEventListener('click', onDocumentClick, { capture: true, passive: true });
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
