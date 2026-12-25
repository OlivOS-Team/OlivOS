'use strict';

// 调律诗篇 (Lanota) 主题行为模块：
// 全屏 60fps Harmony!! 点击特效画布、四色双尖七切面六棱音矿卡片徽章、
// 侧栏与登录页三色音矿圆章、低透明星盘与飘浮晶矿背景层、#connection 调律态同步；
// 严格遵循离线 CSP（不注入 <style>、零外链）与完整 unmount() 清理契约。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['lanota'] = (() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const MAX_HARMONY_BURSTS = 12;
  const HARMONY_BASE_DURATION_MS = 620;
  const HARMONY_SELECTOR = [
    'button',
    '.button-link',
    '[role="button"]',
    '.theme-card',
    '.ln-card-crystal',
    '.ln-crest',
    '.ln-login-crest',
    '#navigation button',
    '#plugin-links button',
    '#plugin-links a',
  ].join(', ');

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

  // ===== 背景星盘刻环与飘浮晶矿层 =====
  function buildAtmosphere() {
    const layer = document.createElement('div');
    layer.className = 'ln-atmosphere';
    layer.setAttribute('aria-hidden', 'true');

    const ringTr = svgEl('svg', {
      class: 'ln-atmo-ring ln-atmo-ring-tr',
      viewBox: '0 0 300 300',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });
    ringTr.append(
      svgEl('circle', {
        cx: '150', cy: '150', r: '138',
        stroke: 'currentColor', 'stroke-width': '1', 'stroke-dasharray': '3 5',
      }),
      svgEl('circle', {
        cx: '150', cy: '150', r: '126',
        stroke: 'currentColor', 'stroke-width': '1.3',
      }),
      svgEl('circle', {
        cx: '150', cy: '150', r: '118',
        stroke: 'currentColor', 'stroke-width': '0.7', opacity: '0.65',
      }),
      svgEl('circle', {
        cx: '150', cy: '150', r: '88',
        stroke: 'currentColor', 'stroke-width': '0.8', 'stroke-dasharray': '8 6',
      }),
      svgEl('polygon', {
        points: '150,24 259,213 41,213',
        stroke: 'currentColor', 'stroke-width': '0.7', opacity: '0.5',
      }),
      svgEl('polygon', {
        points: '150,276 259,87 41,87',
        stroke: 'currentColor', 'stroke-width': '0.7', opacity: '0.5',
      }),
      svgEl('path', {
        d: 'M150 6 L154 24 L150 20 L146 24 Z'
          + ' M150 294 L154 276 L150 280 L146 276 Z'
          + ' M6 150 L24 146 L20 150 L24 154 Z'
          + ' M294 150 L276 146 L280 150 L276 154 Z',
        fill: 'currentColor',
      }),
    );

    const ringBl = svgEl('svg', {
      class: 'ln-atmo-ring ln-atmo-ring-bl',
      viewBox: '0 0 240 240',
      fill: 'none',
      'aria-hidden': 'true',
      focusable: 'false',
    });
    ringBl.append(
      svgEl('circle', {
        cx: '120', cy: '120', r: '108',
        stroke: 'currentColor', 'stroke-width': '1',
      }),
      svgEl('circle', {
        cx: '120', cy: '120', r: '96',
        stroke: 'currentColor', 'stroke-width': '0.8', 'stroke-dasharray': '2 6',
      }),
      svgEl('circle', {
        cx: '120', cy: '120', r: '64',
        stroke: 'currentColor', 'stroke-width': '0.8',
      }),
      svgEl('line', {
        x1: '120', y1: '8', x2: '120', y2: '232',
        stroke: 'currentColor', 'stroke-width': '0.6', opacity: '0.45',
      }),
      svgEl('line', {
        x1: '8', y1: '120', x2: '232', y2: '120',
        stroke: 'currentColor', 'stroke-width': '0.6', opacity: '0.45',
      }),
    );

    layer.append(ringTr, ringBl);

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

  function isTriggerDisabled(el) {
    if (!el) return true;
    if ('disabled' in el && el.disabled) return true;
    if (el.getAttribute('aria-disabled') === 'true') return true;
    try {
      if (el.matches(':disabled')) return true;
    } catch {
      // Ignore environments without :disabled selector support.
    }
    return false;
  }

  function onDocumentClick(event) {
    if (!mounted) return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const trigger = target.closest(HARMONY_SELECTOR);
    if (!trigger || isTriggerDisabled(trigger)) return;

    let x = event.clientX;
    let y = event.clientY;
    if ((!x && !y) || !Number.isFinite(x) || !Number.isFinite(y)) {
      const rect = trigger.getBoundingClientRect();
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
