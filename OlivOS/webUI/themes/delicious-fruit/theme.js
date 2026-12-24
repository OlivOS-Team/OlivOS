'use strict';

// 美味水果 (Delicious Fruit) 主题行为模块：
// 嵌入 1:1 像素级原版 IWBTG / Delicious Fruit 红苹果双帧动画 (21x24 @ 300ms)、
// 原版 YoYoYo 引擎 Kid 死亡 50 FPS 像素血喷溅 (sprBlood 3 形态 / 36 向放射 / 重力抛物线)、
// 飘动水果/万圣火星背景氛围、按钮像素火星点击反馈与动态评分评语。
// 严格遵循离线 CSP（不注入 <style>、零外链）与完整 unmount() 清理契约。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['delicious-fruit'] = (() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const SPRITE_W = 21;
  const SPRITE_H = 24;
  const FRAME_MS = 300;
  const MAX_SPARKS = 36;
  const BLOOD_COLOR = '#ff0000';
  const BLOOD_PIXEL = 2;
  const BLOOD_STEP_MS = 20;
  const BLOOD_EMITTER_STEPS = 16;
  const BLOOD_PER_STEP = 18;
  const MAX_BLOOD_PARTICLES = 900;

  // 1:1 exact palette & horizontal pixel runs from delicious-fruit.com/images/cherry.gif (df_cherry.gif, 21x24, 2 frames)
  const PALETTE = [
    '#050000', '#0b0b0b', '#0c0c0c', '#1c1c1c',
    '#212121', '#750000', '#ff0000', '#ff5b5b',
  ];
  // Each run: [x, y, width, paletteIndex]
  const APPLE_FRAMES = [
    [
      [16,0,3,0],[15,1,4,0],[15,2,4,0],[6,3,6,0],[12,3,1,5],[13,3,4,0],[5,4,1,0],[6,4,1,5],
      [7,4,4,6],[11,4,2,7],[13,4,3,0],[4,5,1,0],[5,5,4,6],[9,5,4,7],[13,5,2,0],[15,5,1,5],
      [16,5,1,2],[17,5,1,4],[3,6,1,3],[4,6,1,5],[5,6,2,6],[7,6,5,7],[12,6,2,0],[14,6,1,7],
      [15,6,1,6],[16,6,2,5],[18,6,1,0],[2,7,1,2],[3,7,1,5],[4,7,3,6],[7,7,4,7],[11,7,3,0],
      [14,7,2,7],[16,7,3,6],[19,7,1,0],[1,8,1,4],[2,8,1,5],[3,8,4,6],[7,8,4,7],[11,8,3,0],
      [14,8,3,7],[17,8,2,6],[19,8,1,5],[20,8,1,0],[1,9,1,0],[2,9,1,5],[3,9,4,6],[7,9,5,7],
      [12,9,1,0],[13,9,4,7],[17,9,3,6],[20,9,1,0],[1,10,1,0],[2,10,5,6],[7,10,10,7],[17,10,3,6],
      [20,10,1,0],[1,11,1,0],[2,11,5,6],[7,11,9,7],[16,11,4,6],[20,11,1,0],[1,12,1,0],[2,12,6,6],
      [8,12,8,7],[16,12,4,6],[20,12,1,0],[1,13,1,0],[2,13,6,6],[8,13,6,7],[14,13,6,6],[20,13,1,0],
      [1,14,1,0],[2,14,9,6],[11,14,1,7],[12,14,8,6],[20,14,1,0],[1,15,1,0],[2,15,18,6],[20,15,1,0],
      [1,16,1,0],[2,16,17,6],[19,16,1,5],[20,16,1,0],[1,17,1,0],[2,17,1,5],[3,17,15,6],[18,17,1,5],
      [19,17,1,3],[2,18,1,0],[3,18,15,6],[18,18,1,2],[2,19,1,0],[3,19,1,5],[4,19,13,6],[17,19,1,5],
      [18,19,1,3],[4,20,1,3],[5,20,12,6],[17,20,1,5],[5,21,1,1],[6,21,1,3],[7,21,1,5],[8,21,7,6],
      [15,21,1,5],[16,21,2,0],[6,22,1,3],[7,22,2,0],[9,22,1,5],[10,22,4,6],[14,22,2,0],[8,23,6,0],
    ],
    [
      [17,1,4,0],[7,2,7,0],[16,2,5,0],[5,3,2,0],[7,3,1,5],[8,3,5,6],[13,3,1,5],[14,3,6,0],
      [4,4,1,3],[5,4,1,5],[6,4,4,6],[10,4,4,7],[14,4,3,0],[3,5,1,2],[4,5,1,5],[5,5,3,6],
      [8,5,6,7],[14,5,2,0],[16,5,1,5],[17,5,1,2],[2,6,1,4],[3,6,1,5],[4,6,4,6],[8,6,5,7],
      [13,6,2,0],[15,6,1,7],[16,6,1,6],[17,6,1,5],[18,6,1,4],[1,7,1,0],[2,7,1,5],[3,7,4,6],
      [7,7,5,7],[12,7,3,0],[15,7,2,7],[17,7,1,6],[18,7,1,5],[19,7,1,0],[1,8,1,0],[2,8,5,6],
      [7,8,4,7],[11,8,3,0],[14,8,3,7],[17,8,2,6],[19,8,1,0],[0,9,1,0],[1,9,1,5],[2,9,5,6],
      [7,9,5,7],[12,9,1,0],[13,9,4,7],[17,9,2,6],[19,9,1,5],[20,9,1,0],[0,10,1,0],[1,10,6,6],
      [7,10,10,7],[17,10,3,6],[20,10,1,0],[0,11,1,0],[1,11,7,6],[8,11,8,7],[16,11,4,6],[20,11,1,0],
      [0,12,1,0],[1,12,7,6],[8,12,8,7],[16,12,4,6],[20,12,1,0],[0,13,1,0],[1,13,9,6],[10,13,4,7],
      [14,13,6,6],[20,13,1,0],[0,14,1,0],[1,14,19,6],[20,14,1,0],[0,15,1,0],[1,15,1,5],[2,15,17,6],
      [19,15,1,5],[20,15,1,0],[1,16,1,0],[2,16,17,6],[19,16,1,0],[1,17,1,0],[2,17,1,5],[3,17,15,6],
      [18,17,1,5],[19,17,1,0],[2,18,1,3],[3,18,1,5],[4,18,13,6],[17,18,1,5],[18,18,1,3],[3,19,1,1],
      [4,19,1,5],[5,19,11,6],[16,19,1,5],[17,19,1,2],[4,20,1,3],[5,20,1,5],[6,20,9,6],[15,20,1,5],
      [16,20,1,3],[5,21,2,0],[7,21,1,5],[8,21,5,6],[13,21,1,5],[14,21,2,0],[7,22,7,0],
    ],
  ];

  const copy = {
    verdictAccounts: { 'zh-CN': '已收录节点', 'en-US': 'Cataloged' },
    verdictEnabled: { 'zh-CN': '就绪槽位', 'en-US': 'Active Slots' },
    verdictBrilliant: { 'zh-CN': '全线在线', 'en-US': 'Brilliant!' },
    verdictGood: { 'zh-CN': '稳定在线', 'en-US': 'Good Run' },
    verdictStandby: { 'zh-CN': '待机观察', 'en-US': 'Standby' },
    appleTitle: { 'zh-CN': '美味水果 · 小心头顶苹果！', 'en-US': 'Delicious Fruit · Watch out for apples!' },
  };

  let mounted = false;
  let currentContext = null;
  let atmosphere = null;
  let sparkLayer = null;
  let bloodCanvas = null;
  let bloodCtx = null;
  let bloodWidth = 0;
  let bloodHeight = 0;
  let bloodDpr = 1;
  let bloodRaf = null;
  let bloodLastTime = 0;
  let bloodAccum = 0;
  let bloodEmitters = [];
  let bloodParticles = [];
  let topChrome = null;
  let brandApple = null;
  let loginApple = null;
  let headerApple = null;
  let animatedSprites = [];
  let frameIndex = 0;
  let frameTimer = null;
  let cardObserver = null;
  let cardFrame = null;
  let motionMedia = null;
  const sparkTimers = new Set();

  function textOf(key) {
    const entry = copy[key];
    return currentContext ? currentContext.localize(entry) : entry['zh-CN'];
  }

  function prefersReducedMotion() {
    return Boolean(motionMedia?.matches);
  }

  function isMotionActive() {
    if (prefersReducedMotion()) return false;
    const scale = parseFloat(
      getComputedStyle(document.documentElement).getPropertyValue('--motion-scale'),
    );
    return Number.isNaN(scale) ? true : scale > 0;
  }

  function buildFrameGroup(runs, hidden) {
    const group = document.createElementNS(SVG_NS, 'g');
    if (hidden) group.setAttribute('hidden', '');
    for (let i = 0; i < runs.length; i += 1) {
      const [x, y, w, colorIdx] = runs[i];
      const rect = document.createElementNS(SVG_NS, 'rect');
      rect.setAttribute('x', String(x));
      rect.setAttribute('y', String(y));
      rect.setAttribute('width', String(w));
      rect.setAttribute('height', '1');
      rect.setAttribute('fill', PALETTE[colorIdx]);
      group.append(rect);
    }
    return group;
  }

  function createAppleSvg(animated) {
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', `0 0 ${SPRITE_W} ${SPRITE_H}`);
    svg.setAttribute('width', String(SPRITE_W));
    svg.setAttribute('height', String(SPRITE_H));
    svg.setAttribute('shape-rendering', 'crispEdges');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    const f0 = buildFrameGroup(APPLE_FRAMES[0], false);
    svg.append(f0);
    if (animated) {
      const f1 = buildFrameGroup(APPLE_FRAMES[1], true);
      svg.append(f1);
      animatedSprites.push([f0, f1]);
    }
    return svg;
  }

  function createAppleBadge(extraClass) {
    const badge = document.createElement('span');
    badge.className = `df-apple-badge ${extraClass}`;
    badge.setAttribute('aria-hidden', 'true');
    badge.title = textOf('appleTitle');
    badge.append(createAppleSvg(true));
    return badge;
  }

  function applySpriteFrame(index) {
    frameIndex = index % 2;
    for (let i = 0; i < animatedSprites.length; i += 1) {
      const [f0, f1] = animatedSprites[i];
      if (frameIndex === 0) {
        f0.removeAttribute('hidden');
        f1.setAttribute('hidden', '');
      } else {
        f0.setAttribute('hidden', '');
        f1.removeAttribute('hidden');
      }
    }
  }

  function syncSpriteTimer() {
    if (frameTimer !== null) {
      window.clearInterval(frameTimer);
      frameTimer = null;
    }
    if (!mounted || !isMotionActive()) {
      applySpriteFrame(0);
      return;
    }
    frameTimer = window.setInterval(() => {
      if (!document.hidden && isMotionActive()) {
        applySpriteFrame(frameIndex === 0 ? 1 : 0);
      }
    }, FRAME_MS);
  }

  function buildAtmosphere() {
    const layer = document.createElement('div');
    layer.className = 'df-atmosphere';
    layer.setAttribute('aria-hidden', 'true');

    const motes = [
      { left: '6%', size: 16, dur: 22, delay: -4, dx: 18, rot: 14, alpha: 0.11 },
      { left: '19%', size: 13, dur: 26, delay: -12, dx: -14, rot: -12, alpha: 0.09 },
      { left: '34%', size: 18, dur: 24, delay: -19, dx: 20, rot: 18, alpha: 0.10 },
      { left: '51%', size: 14, dur: 28, delay: -7, dx: -16, rot: -15, alpha: 0.09 },
      { left: '68%', size: 17, dur: 21, delay: -15, dx: 12, rot: 12, alpha: 0.11 },
      { left: '83%', size: 15, dur: 25, delay: -2, dx: -18, rot: -16, alpha: 0.10 },
      { left: '93%', size: 13, dur: 23, delay: -10, dx: 10, rot: 10, alpha: 0.08 },
    ];
    for (const item of motes) {
      const mote = document.createElement('span');
      mote.className = 'df-atmo-mote';
      mote.style.setProperty('--df-left', item.left);
      mote.style.setProperty('--df-size', `${item.size}px`);
      mote.style.setProperty('--df-dur', `${item.dur}s`);
      mote.style.setProperty('--df-delay', `${item.delay}s`);
      mote.style.setProperty('--df-drift-x', `${item.dx}px`);
      mote.style.setProperty('--df-drift-rot', `${item.rot}deg`);
      mote.style.setProperty('--df-particle-alpha', String(item.alpha));
      mote.append(createAppleSvg(false));
      layer.append(mote);
    }

    const embers = [
      { left: '11%', size: 4, dur: 11, delay: -2, dx: 16, color: '#ec894e', alpha: 0.45 },
      { left: '24%', size: 5, dur: 14, delay: -6, dx: -12, color: '#ffcf4d', alpha: 0.38 },
      { left: '39%', size: 4, dur: 12, delay: -9, dx: 14, color: '#b478ff', alpha: 0.35 },
      { left: '56%', size: 5, dur: 15, delay: -3, dx: -18, color: '#ec894e', alpha: 0.42 },
      { left: '72%', size: 4, dur: 10, delay: -7, dx: 12, color: '#ffcf4d', alpha: 0.40 },
      { left: '88%', size: 5, dur: 13, delay: -5, dx: -14, color: '#b478ff', alpha: 0.36 },
      { left: '46%', size: 3, dur: 9, delay: -1, dx: 10, color: '#ec894e', alpha: 0.48 },
      { left: '63%', size: 4, dur: 12, delay: -11, dx: -10, color: '#ffcf4d', alpha: 0.38 },
    ];
    for (const item of embers) {
      const ember = document.createElement('span');
      ember.className = 'df-atmo-ember';
      ember.style.setProperty('--df-left', item.left);
      ember.style.setProperty('--df-size', `${item.size}px`);
      ember.style.setProperty('--df-dur', `${item.dur}s`);
      ember.style.setProperty('--df-delay', `${item.delay}s`);
      ember.style.setProperty('--df-drift-x', `${item.dx}px`);
      ember.style.setProperty('--df-ember-color', item.color);
      ember.style.setProperty('--df-particle-alpha', String(item.alpha));
      layer.append(ember);
    }
    return layer;
  }

  function spawnPixelSparks(x, y) {
    if (!mounted || !sparkLayer || !isMotionActive()) return;
    if (sparkLayer.childElementCount >= MAX_SPARKS) return;
    const rootStyle = getComputedStyle(document.documentElement);
    const colors = [
      rootStyle.getPropertyValue('--df-spark-1').trim() || '#d91a2a',
      rootStyle.getPropertyValue('--df-spark-2').trim() || '#f5b800',
      rootStyle.getPropertyValue('--df-spark-3').trim() || '#22a544',
    ];
    const count = 8;
    for (let i = 0; i < count; i += 1) {
      const spark = document.createElement('span');
      spark.className = 'df-spark';
      const angle = (Math.PI * 2 * i) / count + ((i % 2) * 0.24 - 0.12);
      const dist = 18 + (i % 3) * 11;
      const dx = Math.round(Math.cos(angle) * dist);
      const dy = Math.round(Math.sin(angle) * dist - 8);
      const size = i % 2 === 0 ? 5 : 4;
      spark.style.left = `${Math.round(x - size / 2)}px`;
      spark.style.top = `${Math.round(y - size / 2)}px`;
      spark.style.setProperty('--df-spark-size', `${size}px`);
      spark.style.setProperty('--df-spark-color', colors[i % colors.length]);
      spark.style.setProperty('--df-sx', `${dx}px`);
      spark.style.setProperty('--df-sy', `${dy}px`);
      spark.style.setProperty('--df-sx-end', `${Math.round(dx * 1.25)}px`);
      spark.style.setProperty('--df-sy-end', `${dy + 14}px`);
      sparkLayer.append(spark);

      const removeSpark = () => {
        if (spark.isConnected) spark.remove();
      };
      spark.addEventListener('animationend', removeSpark, { once: true });
      const fallback = window.setTimeout(() => {
        sparkTimers.delete(fallback);
        removeSpark();
      }, 480);
      sparkTimers.add(fallback);
    }
  }

  function triggerAppleTease(badge) {
    if (!badge || !isMotionActive()) return;
    badge.classList.remove('is-teasing');
    void badge.offsetWidth;
    badge.classList.add('is-teasing');
    const clear = () => badge.classList.remove('is-teasing');
    badge.addEventListener('animationend', clear, { once: true });
  }

  function ensureBloodCanvasSize() {
    if (!bloodCanvas) return;
    const width = Math.max(1, window.innerWidth || document.documentElement.clientWidth || 1);
    const height = Math.max(1, window.innerHeight || document.documentElement.clientHeight || 1);
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (width === bloodWidth && height === bloodHeight && dpr === bloodDpr) return;
    bloodWidth = width;
    bloodHeight = height;
    bloodDpr = dpr;
    bloodCanvas.width = Math.round(width * dpr);
    bloodCanvas.height = Math.round(height * dpr);
    if (bloodCtx) {
      bloodCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      bloodCtx.imageSmoothingEnabled = false;
    }
  }

  function clearBlood() {
    if (bloodRaf !== null) {
      cancelAnimationFrame(bloodRaf);
      bloodRaf = null;
    }
    bloodEmitters = [];
    bloodParticles = [];
    bloodLastTime = 0;
    bloodAccum = 0;
    if (bloodCtx && bloodCanvas) {
      bloodCtx.clearRect(0, 0, bloodWidth, bloodHeight);
    }
    if (bloodCanvas) {
      delete bloodCanvas.dataset.dfBloodActive;
    }
  }

  // 还原 YoYoYo_Engine objBlood: direction = irandom(35)*10, speed = random(6), gravity = 0.1 + random(0.2)
  function emitBloodWave(x, y, count) {
    for (let i = 0; i < count; i += 1) {
      if (bloodParticles.length >= MAX_BLOOD_PARTICLES) {
        bloodParticles.shift();
      }
      const angle = Math.floor(Math.random() * 36) * (Math.PI / 18);
      const speed = Math.random() * 6;
      bloodParticles.push({
        x,
        y,
        vx: Math.cos(angle) * speed,
        vy: -Math.sin(angle) * speed,
        gravity: 0.1 + Math.random() * 0.2,
        shape: Math.floor(Math.random() * 3),
        age: 0,
        maxAge: 75 + Math.floor(Math.random() * 35),
      });
    }
  }

  function stepBloodPhysics() {
    for (let i = bloodEmitters.length - 1; i >= 0; i -= 1) {
      const emitter = bloodEmitters[i];
      emitBloodWave(emitter.x, emitter.y, BLOOD_PER_STEP);
      emitter.stepsLeft -= 1;
      if (emitter.stepsLeft <= 0) {
        bloodEmitters.splice(i, 1);
      }
    }
    for (let i = bloodParticles.length - 1; i >= 0; i -= 1) {
      const p = bloodParticles[i];
      p.vy += p.gravity;
      p.x += p.vx;
      p.y += p.vy;
      p.age += 1;
      if (
        p.age >= p.maxAge
        || p.x < -16
        || p.x > bloodWidth + 16
        || p.y > bloodHeight + 16
      ) {
        bloodParticles.splice(i, 1);
      }
    }
  }

  // 1:1 复刻 sprBlood_0 (2x1), sprBlood_1 (1x1), sprBlood_2 (3px L 血滴), 纯 #ff0000
  function drawBloodFrame() {
    if (!bloodCtx) return;
    bloodCtx.clearRect(0, 0, bloodWidth, bloodHeight);
    bloodCtx.fillStyle = BLOOD_COLOR;
    const s = BLOOD_PIXEL;
    for (let i = 0; i < bloodParticles.length; i += 1) {
      const p = bloodParticles[i];
      const fadeStart = p.maxAge * 0.75;
      const alpha = p.age <= fadeStart ? 1 : Math.max(0, 1 - (p.age - fadeStart) / (p.maxAge - fadeStart));
      if (alpha <= 0) continue;
      bloodCtx.globalAlpha = alpha;
      const px = Math.round(p.x);
      const py = Math.round(p.y);
      if (p.shape === 0) {
        bloodCtx.fillRect(px, py, s * 2, s);
      } else if (p.shape === 1) {
        bloodCtx.fillRect(px, py, s, s);
      } else {
        bloodCtx.fillRect(px + s, py, s, s);
        bloodCtx.fillRect(px, py + s, s * 2, s);
      }
    }
    bloodCtx.globalAlpha = 1;
  }

  function tickBlood(timestamp) {
    if (!mounted || !isMotionActive()) {
      clearBlood();
      return;
    }
    if (!bloodLastTime) bloodLastTime = timestamp;
    const delta = Math.min(60, Math.max(0, timestamp - bloodLastTime));
    bloodLastTime = timestamp;
    bloodAccum += delta;
    while (bloodAccum >= BLOOD_STEP_MS) {
      stepBloodPhysics();
      bloodAccum -= BLOOD_STEP_MS;
    }
    if (!bloodEmitters.length && !bloodParticles.length) {
      clearBlood();
      return;
    }
    drawBloodFrame();
    bloodRaf = requestAnimationFrame(tickBlood);
  }

  function spawnKidBlood(x, y) {
    if (!mounted || !bloodCanvas || !bloodCtx || !isMotionActive()) return;
    ensureBloodCanvasSize();
    bloodEmitters.push({ x, y, stepsLeft: BLOOD_EMITTER_STEPS - 1 });
    emitBloodWave(x, y, BLOOD_PER_STEP);
    stepBloodPhysics();
    drawBloodFrame();
    bloodCanvas.dataset.dfBloodActive = 'true';
    if (bloodRaf === null) {
      bloodLastTime = 0;
      bloodAccum = 0;
      bloodRaf = requestAnimationFrame(tickBlood);
    }
  }

  function onWindowResize() {
    if (mounted && (bloodEmitters.length || bloodParticles.length)) {
      ensureBloodCanvasSize();
      drawBloodFrame();
    }
  }

  function onDocumentClick(event) {
    if (!mounted) return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;

    const apple = target.closest('.df-apple-badge');
    if (apple) {
      triggerAppleTease(apple);
      const rect = apple.getBoundingClientRect();
      spawnKidBlood(rect.left + rect.width / 2, rect.top + rect.height / 2);
      return;
    }

    const trigger = target.closest(
      'button.primary, .button-link.primary, [data-reload-button], #dashboard-reload-plugins, #check-update',
    );
    if (!trigger || trigger.disabled) return;
    let x = event.clientX;
    let y = event.clientY;
    if (!x && !y) {
      const rect = trigger.getBoundingClientRect();
      x = rect.left + rect.width / 2;
      y = rect.top + rect.height / 2;
    }
    spawnPixelSparks(x, y);
  }

  function decorateStatusCards() {
    const cards = [...document.querySelectorAll('#status-cards .card')];
    if (cards.length < 4) return;
    const nums = cards.map((card) => {
      const raw = card.querySelector('strong')?.textContent || '';
      return Number(raw.replace(/[^\d.-]/g, '')) || 0;
    });
    const enabled = nums[2];
    const online = nums[3];
    const verdicts = [
      null,
      textOf('verdictAccounts'),
      textOf('verdictEnabled'),
      enabled > 0 && online >= enabled
        ? textOf('verdictBrilliant')
        : online > 0
          ? textOf('verdictGood')
          : textOf('verdictStandby'),
    ];
    for (let i = 1; i < cards.length; i += 1) {
      const card = cards[i];
      let note = card.querySelector('.df-rating-verdict');
      if (!note) {
        note = document.createElement('span');
        note.className = 'df-rating-verdict';
        card.append(note);
      }
      note.textContent = verdicts[i];
    }
  }

  function observeStatusCards() {
    const host = document.getElementById('status-cards');
    if (!host || cardObserver) return;
    cardObserver = new MutationObserver(() => {
      if (cardFrame !== null) cancelAnimationFrame(cardFrame);
      cardFrame = requestAnimationFrame(() => {
        cardFrame = null;
        if (mounted) decorateStatusCards();
      });
    });
    cardObserver.observe(host, { childList: true });
    decorateStatusCards();
  }

  function refreshCopyAndMotion() {
    if (brandApple) brandApple.title = textOf('appleTitle');
    if (loginApple) loginApple.title = textOf('appleTitle');
    if (headerApple) headerApple.title = textOf('appleTitle');
    syncSpriteTimer();
    decorateStatusCards();
  }

  function onThemeApplied() {
    if (!mounted) return;
    refreshCopyAndMotion();
  }

  function onMotionChange() {
    if (!mounted) return;
    if (!isMotionActive()) clearBlood();
    syncSpriteTimer();
  }

  function cleanup() {
    mounted = false;
    clearBlood();
    if (frameTimer !== null) {
      window.clearInterval(frameTimer);
      frameTimer = null;
    }
    for (const id of sparkTimers) window.clearTimeout(id);
    sparkTimers.clear();
    if (cardFrame !== null) {
      cancelAnimationFrame(cardFrame);
      cardFrame = null;
    }
    cardObserver?.disconnect();
    cardObserver = null;
    motionMedia?.removeEventListener?.('change', onMotionChange);
    motionMedia = null;
    document.removeEventListener('click', onDocumentClick);
    window.removeEventListener('olivos:theme-applied', onThemeApplied);
    window.removeEventListener('resize', onWindowResize);
    atmosphere?.remove();
    sparkLayer?.remove();
    bloodCanvas?.remove();
    topChrome?.remove();
    brandApple?.remove();
    loginApple?.remove();
    document.querySelectorAll('.df-rating-verdict').forEach((node) => node.remove());
    atmosphere = null;
    sparkLayer = null;
    bloodCanvas = null;
    bloodCtx = null;
    bloodWidth = 0;
    bloodHeight = 0;
    bloodDpr = 1;
    topChrome = null;
    brandApple = null;
    loginApple = null;
    headerApple = null;
    animatedSprites = [];
    currentContext = null;
    frameIndex = 0;
  }

  return {
    mount(context) {
      if (mounted) cleanup();
      mounted = true;
      currentContext = context;
      motionMedia = window.matchMedia('(prefers-reduced-motion: reduce)');
      motionMedia.addEventListener?.('change', onMotionChange);

      atmosphere = buildAtmosphere();
      context.body.prepend(atmosphere);

      sparkLayer = document.createElement('div');
      sparkLayer.className = 'df-spark-layer';
      sparkLayer.setAttribute('aria-hidden', 'true');
      context.body.append(sparkLayer);

      bloodCanvas = document.createElement('canvas');
      bloodCanvas.className = 'df-blood-canvas';
      bloodCanvas.setAttribute('aria-hidden', 'true');
      bloodCtx = bloodCanvas.getContext?.('2d') || null;
      context.body.append(bloodCanvas);
      window.addEventListener('resize', onWindowResize);

      const sidebarBrand = document.querySelector('#sidebar .brand');
      if (sidebarBrand) {
        brandApple = createAppleBadge('df-brand-apple');
        sidebarBrand.append(brandApple);
      }

      const loginBrand = document.querySelector('#login .brand');
      if (loginBrand) {
        loginApple = createAppleBadge('df-login-apple');
        loginBrand.append(loginApple);
      }

      const header = document.querySelector('#shell > main > header');
      const connection = document.getElementById('connection');
      if (header) {
        topChrome = document.createElement('div');
        topChrome.className = 'df-top-chrome';
        headerApple = createAppleBadge('df-header-apple');
        topChrome.append(headerApple);
        header.insertBefore(topChrome, connection || null);
      }

      document.addEventListener('click', onDocumentClick);
      window.addEventListener('olivos:theme-applied', onThemeApplied);

      observeStatusCards();
      refreshCopyAndMotion();
    },
    update(context) {
      if (!mounted) return;
      currentContext = context;
      refreshCopyAndMotion();
    },
    unmount() {
      cleanup();
    },
  };
})();
