'use strict';

// 美味水果 (Delicious Fruit) 主题行为模块：
// 嵌入 1:1 像素级原版 IWBTG / Delicious Fruit 红苹果双帧动画 (21x24 @ 300ms)、
// I Wanna 背景飘动层（Kid / 云 / 苹果树 / 砖块 / 刺儿 / SAVE / 藤蔓 / 水 / 红苹果 / 万圣火星）、
// 原版 YoYoYo 引擎 Kid 死亡 50 FPS 像素血喷溅 (sprBlood 3 形态 / 36 向放射 / 重力抛物线)、动态评分评语与精简底部横条。
// 严格遵循离线 CSP（不注入 <style>、零外链）与完整 unmount() 清理契约。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['delicious-fruit'] = (() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const SPRITE_W = 21;
  const SPRITE_H = 24;
  const FRAME_MS = 300;
  const BLOOD_COLOR = '#ff0000';
  const BLOOD_PIXEL = 2;
  const BLOOD_STEP_MS = 20;
  const BLOOD_APPLE_STEPS = 7;
  const BLOOD_APPLE_PER_STEP = 11;
  const BLOOD_APPLE_RADIUS = 78;
  const BLOOD_CLICK_STEPS = 5;
  const BLOOD_CLICK_PER_STEP = 9;
  const BLOOD_CLICK_RADIUS = 62;
  const MAX_BLOOD_PARTICLES = 420;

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

  // 插件页由 #plugin-page 承载全高 iframe，绝不追加页脚。
  const footerPages = new Set([
    'dashboard', 'accounts', 'logs', 'notifications', 'performance',
    'themes', 'terminals', 'plugins', 'settings',
  ]);

  const copy = {
    footerLead: { 'zh-CN': '美味水果', 'en-US': 'Delicious Fruit' },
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
  let bloodCanvas = null;
  let bloodCtx = null;
  let bloodWidth = 0;
  let bloodHeight = 0;
  let bloodDpr = 1;
  let bloodRaf = null;
  let bloodLastTime = 0;
  let bloodAccum = 0;
  let bloodLeft = Infinity;
  let bloodTop = Infinity;
  let bloodRight = -Infinity;
  let bloodBottom = -Infinity;
  const bloodEmitters = [];
  const bloodParticles = [];
  let topChrome = null;
  let brandApple = null;
  let loginApple = null;
  let headerApple = null;
  let pageFooter = null;
  let footerLead = null;
  let animatedSprites = [];
  let frameIndex = 0;
  let frameTimer = null;
  let cardObserver = null;
  let motionMedia = null;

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
    if (animated) {
      svg.append(buildFrameGroup(APPLE_FRAMES[0], false), buildFrameGroup(APPLE_FRAMES[1], true));
    } else {
      // 背景苹果不切帧，每种颜色的像素行合并到一条路径。
      const paths = PALETTE.map(() => '');
      for (const [x, y, w, color] of APPLE_FRAMES[0]) {
        paths[color] += `M${x} ${y}h${w}v1h-${w}z`;
      }
      paths.forEach((d, index) => {
        const path = document.createElementNS(SVG_NS, 'path');
        path.setAttribute('fill', PALETTE[index]);
        path.setAttribute('d', d);
        svg.append(path);
      });
    }
    return svg;
  }

  function createAppleBadge(extraClass) {
    const badge = document.createElement('span');
    badge.className = `df-apple-badge ${extraClass}`;
    badge.setAttribute('aria-hidden', 'true');
    badge.title = textOf('appleTitle');
    const svg = animatedSprites.length ? animatedSprites[0].cloneNode(true) : createAppleSvg(true);
    animatedSprites.push(svg);
    badge.append(svg);
    return badge;
  }

  function applySpriteFrame(index) {
    frameIndex = index % 2;
    for (let i = 0; i < animatedSprites.length; i += 1) {
      const [f0, f1] = animatedSprites[i].children;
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
    if (!mounted || document.hidden || !isMotionActive()) {
      if (frameTimer !== null) {
        window.clearInterval(frameTimer);
        frameTimer = null;
      }
      if (frameIndex !== 0) applySpriteFrame(0);
      if (bloodRaf !== null) clearBlood();
      return;
    }
    if (frameTimer === null) {
      frameTimer = window.setInterval(() => applySpriteFrame(1 - frameIndex), FRAME_MS);
    }
  }

  const BG_SCENE = {"kid_idle":{"w":24,"h":21,"src":"iVBORw0KGgoAAAANSUhEUgAAABgAAAAVCAYAAABc6S4mAAABc0lEQVR42q1VoW7DMBQ8R5WlgJGAgYKSgUmDBY0qDQUNr3CKNDrYD5hUaWQscHTSVLiCfUBo1YKyTioYHQwZaGXigdnZi2M7SdVHrDj23fPd8zP7XOdoiuEoAQCJ5mAbA6/XBfz2MnKuW+wK63xwCnDyX6o97U9gA5+/PtbW3N0/dTuBS3cNHo6nlfEoidpI02Ry0GU3lWa/zCqjK5webNY5hqOELXZFxWQtCQ0fidfkNzWmROP9MrOS6Lgyqoi5LtpWmZy2yFYTHmymmATb/wxK8LCv9P6eevW2Ejxzjgsh6JzUsmhgCh72MxTvf3PRxEnKDsSDWq2nlqwpWTSB02gtl1YmAMC+OK+AlyXYIIkLvObBx/UNAMiZELXFMedYVSXsdNl6ADBzAMTqZJrkLHmorfnJXwCA0ftjrSKz98RENgDlKSiJAre2CGuZ6larwE3z2UoI26PjzN570RzdlBnf8qhm53kipQe8/YNzPhjgVPEL4/aln6vVTfkAAAAASUVORK5CYII="},"kid_run1":{"w":25,"h":21,"src":"iVBORw0KGgoAAAANSUhEUgAAABkAAAAVCAYAAACzK0UYAAABg0lEQVR42q2VMUjDQBSG/wshmEECHbs6SKeMIuKidOqm3STg6lhwcBEEFwcho6sgbrZbp6CLhOLoVDq4SqeAOKRkiUPvwuVyd7krvuUgd3nfe/+fdyHv8xwm0e/5AFAaHCWJkNO1BZzsdpTnJotM+tz5LwC3X9J37DqRAZ4frxtnzs5v7TtR+cAA/v6otm4sl4lMbcY7sAxepnwW11ZVaD1J5jn6PZ9MFlnNeCYPHzpQq/FPdI04zfNZLAWxOBS+LqIbxiU1PjKomkFXMpNEyLJeRQXwu1T/75G2cxnETcMAO0VRS9yoUgD43RjZeL3XOa2Dt7gGVpwnyvsoUgBYcpX5TDqmkgOAfHmesv1sjKpqBpCFCGh4koZBJROTLmp50WYgXQA4+PxBGgYEQFl1RWEMsOd5+CgKbB9dNDL+vj0AAOHnS/l10Y5wswYoveJBFCC9TrRzYvGDqjpINPMmnfjjwUCb9XU6bVw/2ipUE393OZQlLk1vXqO76+r+RXgyxKbxB+k5pwvsrFBtAAAAAElFTkSuQmCC"},"kid_run2":{"w":25,"h":21,"src":"iVBORw0KGgoAAAANSUhEUgAAABkAAAAVCAYAAACzK0UYAAABfUlEQVR42mM8fP07AzHAVZOTgYGB4T8RShl3o5nJQqoFQepCONWtu/kOqzgTtSxAkv8P1UOaT7BZsHRBLYaa6IRm0n2CKx5gFnBaFqLQZAcXMcFEKOKZGEgEyMH0/Xg/Co0L4I2T3de/M7hqcjKuu/kOJeJhwYMM8FlEMOIXQ+lYpDD/frwfq0UwYIuWuhixZcYXqIr+xxLhapilP7BFUgcbG4Pyr18MEte/IxsOT1EwCziloOH/rBCvz3/gCK7/UNczoidXbBbA2O/WQuSEglEt5kDywA8kSxjvsrH9V/71i2gLYIbjinxY0MGiAmvEx6KFO75IxmUBRsQf1eeHx4Pyr18olhBjAaEMCU9dyBYxMDAwNPz6haLLnI2N4eSvXwy8TpkYJn7eN52BgYGBETl/4UzCUIvgKWw7EuckmqUwy6AWYC1O8OYTmIXbEYbjq6wYsbmeKEtgoKMkBKcle7duxVswEm0JkkXIBv8ntgQmutKq6FmDxAshOakBAAuts24wzGsSAAAAAElFTkSuQmCC"},"kid_jump":{"w":18,"h":23,"src":"iVBORw0KGgoAAAANSUhEUgAAABIAAAAXCAYAAAAGAx/kAAABY0lEQVR42qWVMW7CMBSG/4cjlAxdMnRgYOUMrD1C6YTEATpygJ6BpVLXSlUnBEeo2FCP0JWhQ4csHaLQSH8HbPQcOwHEkyxLz/aX9/78ToQkdGQiAOAn4yGlOpu0Qe5HeSth/VUEud6lELVOe+YQJEESKYAU4HSUe4PbBVPAm6ejnCnAVJ3vdeny/vp0eWtdLZXbhTefFPucapqRJElcI6eT06Q5VB7GGBhjaIzhsbU3O7QGjVa8+DOGWldxhowJHgNl47kDeXoJSQ+SDayw3/NObRRI6rqGLK1UswgkGyxQrA4b8kkrXEoSiYMELVhoPmm3g2sz8JF7elfEIFEfFSsgG7dr1AAcTdlqyJu7xyD3+/ECAMebqp0tS/u2ZidgFhJcjQD03O97C5/7fbA3VomnkYKIghAAbodDl+fPbufMG1SlNZJNVZ37qWUTlrgqNlWFa6L3QF4NCQyphJRL/iAA8A9PK8m1STottQAAAABJRU5ErkJggg=="},"kid_fall":{"w":25,"h":20,"src":"iVBORw0KGgoAAAANSUhEUgAAABkAAAAUCAYAAAB4d5a9AAABkElEQVR42q1VsU7DMBB914SUDiwdGBiaoQOfgFj5BGBDkVgZOzEhVWKBqSMrEmKi9BNYKz6hA0M6MDBkYahqWh1D49a+2GkiOOnkOD7f8907n4mZUUVaRABQxZhmwmdYF+D0sO21G00y5//GfwEY65zvqReJC+D58aZgc3F5Wz8SHw8ugD+lqyxNreOeNfqIb6Cm+KIok1KQ/EQ0mmTOVMzGA2v0yVbin/IxETkXKbKAwlC4ZeaCvgCm8q5QHg+88yAICkp3UYSuUjhnxnBT32vmEn3ygzw1n73SyH+CwJkuBoAhEclydQHo7+x1tdY+s4F3lst1lWnAEAB9RBF3laoMoJ37CkHztVgs/MQngkhJsrMSBYB1cZgZ983mmoeuUhZIFYBtnZh0qzeBAKCvlLXrKIrwrhT2Tq4KHr/fHgCAPPdscxmv53NtSH2lSAIIh955flA2uzG5Hq04jgGAv6ZTKwWyvMV/a22/0wEAStPU3VbSNAUAyg0LbcbUGTNkQzQBvJF4Iip0V9ezIAEA4BdjZNnORxwXkgAAAABJRU5ErkJggg=="},"kid_slide":{"w":21,"h":20,"src":"iVBORw0KGgoAAAANSUhEUgAAABUAAAAUCAYAAABiS3YzAAABUElEQVR42p2VsW6DMBCG/4siC4YuGXmBPkKUtY/QjlWlrh3ZslSq1AdgzFoJdULJI2SN8ggdWDuyZMDy4g5wYIwNpichkG0+///dYQgAIgAANMKC5MyCtT3weL/xLj79VEG7rkyVU0BjXkehSm3g99f7aPHz62eYUlcuGRjv0sE92H6I7aWFogjQJtRlm6NV7IUWRk6ptdXB2a4Z9SWbVFcYBV9JR8tMAXJAFxNAAKD2PmgTF9RUnw/fHQBLIUA8EAGIkwz1b+rOZ9JsxPO5x0kpRFMoF6A6Ns+bJ3SwEHAHZbtdXybunM6BSyH6PmXYXIUZVh2btfUlw4unT5ecUKNixrsUuaESANlQAqDvHt5GkNv5gK0QuCo1GP/oYQBAe6Ua+3Zr3M6HEZBjayiyr327ocs+wZ0SYuBVKciZb38Elf3foAu5IN9r3wkk8f/4A7/pgPDgqlbPAAAAAElFTkSuQmCC"},"cloud_classic":{"w":32,"h":24,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAYCAYAAACbU/80AAAA+ElEQVR42sVWQRKDMAhkM/7N97QP8T3t6+ihTYtIEkCtzHhIotndBFZA+WA1RmYTZMGZ1/gAUvsho1qD7yEx7VE9IOoiUujA+BCsRPlvBO7PDQmKkPAe/zduj/ej53QcRWAI1AoPAYxqPJB4nsrYJOe0M9vD3gFgRaKcDa4qo18FJylv7cuSAB9ZMhGvwIl37krQQhdHeRPBJeqJCOU3hmmtUStOeIPtetLxeu4XcUbLJdEzIq1smduq5Vpd13PWScDrhK1jXmZ7bQRe7z38L6hglmIvuIB1pT/3WrCRh8h3JHC0J9z0giKTzT5RgXELL9WUNr5NtekvOFpQ4bBguu0AAAAASUVORK5CYII="},"cloud_smile":{"w":16,"h":16,"src":"iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAbklEQVR42rVTWw7AIAyCxvtfmX3MGJ+1xq1ftREEYom2hFhxaABIiuFJFqydgvPlotZwWdcEPJXfZ2GboIb+cwv/EdS5eBlZxKeXj71nNq/MyOqZpPIb00p+T7KykSIZRELkSrZjh/02ztaZmzkeKqMoLnNUMwMAAAAASUVORK5CYII="},"tree_apple":{"w":111,"h":168,"src":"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"},"brick_grass":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAABlElEQVR42mNUqmX4z0AFoJ0szHB17luixWGACaYIl6H4xNHlcanHB5gIGUCsoei+xGUWTFzIHoJZ8AUpssHaycIMz++8JckRDAwMGHrQ1bCgCwrZo2qE8dENRRZHVyOpIoyiRsgeIYbOZ8FmATpA1owshsuB+AC6eiZcFsIswGYpLBSQHYUuhy6OK/qYcCnCxaYUoNvFxDDAgAlbEJIDsIUSNjPR1bEQaxg5UUGMeiZaxDMpgIVSy/EFM7bsi9UBlFgsW/AXQ06WQYDh8QRmosxg9H0g/B/d5dfcIXytndh9uUUBom5BlxFeCyYbncMbYiGr5BkYF3YZoVTHmZXn8Br6Hc3DhBzBwMDAsCbsIYqlKICRgeE/Nrywy+g/FzMDCsallhD2fSCMUw5vQTS93Qinz0kBsCjDmggzAwQwLd7wAacGbOqpUhIOFGBkZKCsTYgvRMytlBgSys4NTAiYWykRVxKSGqf40gc5IcZEzSAnRy8TteOdVD2Dp0EyYh3AQq/sNrxCALksIFR9Uz0EKC2I0AEAdZfAn4tPdZkAAAAASUVORK5CYII="},"brick_dirt":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAA7ElEQVR42mOU42b9zzCAgIlhgAFLtr4oAwMDA4OWggRRGrI3XkblQ/UPSAhkGohQHgK4JK49eEFzy3GGACHLqZoGyLWc6T/j8MgFGA4gNjfQtBygpyNw5gKcjrj4epiVhOi+DV12Dq8GMW5W6oYAufFNrXTCQq7G7I2XGab66w5sGkCvmMgBjLjaA1P9dTHSA7Xjn2AIrI4yoqnlKO0BFN/jyeuU1v+DrhxgpLRNiC9EtBQkCCZUmoUAseUEC6lxOpXCugDdPiZqBjk5epmoHe+k6hl8LaKR1zOiV3YbXiGAXBZQ2oJiosRyagAAzME1cAI0VcAAAAAASUVORK5CYII="},"brick_castle":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAA1ElEQVR42mPkY+f7zzCAgHHLxqMD64Bg3+jBEQLz50xjYGBgYEhMyWKgJ58J5pL7D++huIxe/METBSM2EbKgxw3dQ2BQFkTz50xjCIrwYshMymRgYGBgcHXzRclChAAp+plwGbJuxTaKfEasfiaGAQZDwwGU5hR8+llgZTIxhhCrlhT9A54NWZCzCbEgKMKLgYGBASObkaOfBVmC1HyODsjRz0TrfE5I/2g5wETrfE5ULqBlPh/01TELtjxMzXxOSD8LtrxLzXxOSP9oe2C0PTDg7QEAU3mpziSJ6OgAAAAASUVORK5CYII="},"brick_metal":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAABQklEQVR42u2XP4qDQBTGf0aLHMA+qbJWewpLLxKw2ZR7Db2C4AGEbQI5gNgEhLAQWVLY2Fj6p3CLoCS6gmaJk8JXDjPf++Z77w3fSEuoEBgKwFrTJk8syzLnMLwSAHAcZ5LElmUB4Ps+AAsEh9JeSJIE27bZex4AumFgmuZD4ENwlL5DURxTliVvqxXAaBJ9OKqq3u3rlGDveXxfLhRFQZ7nfB0OzS3GxFAc5a/DWZaRpilRFBHH8cP1HYLTUUA3DN43G4Ig4Hg88rnboRvG6ORDcToK1LX+2G7/1YR9OK7r3u2TllCtNa15B5IkeerY1QR83+cchuLfgZnATGABIEmSWAJVVc09MBMQ64jaUzCFI6obX2lPwVSOqL70aziidgkmd0S3JRDiiG4VEO6I6p/Ls+NlHFGjgIj4OZ2uBEQq8Au4jBfvftWm6AAAAABJRU5ErkJggg=="},"spike_up":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAs0lEQVR42uXVuw2AIBSF4YOxYAFLd2FDS9dhAUsnsIMF7LDSGKPyuCqXeOobkv9rENAaqZNKOQCYtRapb1TIvIpSP4wjJms3if8IrPUAYIwhKZQnsK9fR1EoS+CsnqpQjoBUynV9772LVShDILQ+RYG/QGx9rAJvgdT6GAW+AtT6UAWeAk/VhyjwE3i63vdT8hJ4o96nwEfgzfo7BR4CX9RfKWQXqPFh/VGhbRonADiZUWABDNmQE7Yplf8AAAAASUVORK5CYII="},"spike_down":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAw0lEQVR42t3VPRKDIBCG4Q8mhReQzhNYpme8jmVOktLr7Hk4gZ2pyGQcSAD5WbKlwuD7UCgG4EDDuQHAc9uCN2itve+UUs7nxhjn2mkcIXci8VjXqtX28J1ISDQeCQA1FT7r3x/QXKCWwrmel0BpBVc9P4FSCr56ngIlFHz1fAVyKnyr5y2QQ+FXPX+BKwoh9X0IpCiE1vcjEKMQU9+XgFW4z3P0H+9/BHwKqfV9CpwVrtSzEBAgSt48LMthRapeQc55AZdsZ3LGq37jAAAAAElFTkSuQmCC"},"spike_left":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAA1ElEQVR42sXXvQ3DIBBA4eeIwguYLruwYUqvwwIpM0E6e4F0ToUby+Lv7mCB91kycEzEyIg1h3AAPEaE5xCO17oC4Ky/OIXTcqPC6oBcWA1QGhYH1IbFAK3hbkBvuBkgFa4GSIeLAVrhLCCF35+P6kHlRoUvAOvwCRgVTuu8jr33eO/NAe4X4wTwXJYD4LvvAGzbZvsPjIJcdsEdxAxgDcmehNqQ4rtAC1J9G0pDmucBKUj3RNS7fcVmwlaI+FRcC1F7F5RC1F9GOYjZ2/AOYga4g/wB4Nqq8TqgdQsAAAAASUVORK5CYII="},"spike_right":{"w":32,"h":32,"src":"iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAA7UlEQVR42sXXwRGDIBAF0E9mDzSgt1TA0QZoKZV4pB0byNEmrCA3cgmZUUNQ2F05OQrzn4swaCwQAeA1TQYXtBsAjCHAeh+t91EbQOliDAEA8PggtCpC2xvaEMo90IJQqYM0hI52lILQ2QHcEKodyAWh1hK2QojrY6qFEPeyOgsxFojPeRbbaAbn8A9CEG7p5QbnflZEHFCCqAFyEHVA3/e4ZApS8L3roDoFueBVBbZl4Wy5YPEpKAWLAY4GswPOBrMBaoObAa3BK8CyLM3LSexEJBVcBEgHZwFawTuAdvBuK9YO/h7JAER74e/5G9qCjP7n17aIAAAAAElFTkSuQmCC"},"save_red":{"w":28,"h":31,"src":"iVBORw0KGgoAAAANSUhEUgAAABwAAAAfCAYAAAD0ma06AAAB5ElEQVR42r2WsW7CMBCG/yBE47eoVBEIA5Q3yDMg8RBtpapi7dyV0g59iUhdO7D4DShVhQldyks0bO4AdmyCYwfanIRyNsd9vvPdBQ+Uwo8ijgpkQ6lXE4sZY5gxphm8L5fyAwDzJME8STRdrD9WqxxA7F2PRnKvrhr0w1A6v2y35b7Qe62WBJjkEFiVmukLARaiguZJgl6rJQ+hQrpBgG4QGIH1fYgamQoVAJuUipBzrt2Zmk4RoQp2PYQR2A/DwvTup1U8Oee5lJrS6lXdFh4oBQD4UcRF+b6Mx9hQ6h3j1Oan+gh9gP/wh1I/XLOps23YoXh8aqLROMPN1afeFn8BsEldz+89vll08JQmYYvIEcXzQAA4D6mEqqB0OAQAkDjWdGFjA/NDEapQ4ukQxHFmoOjp7kk6tBi669WaNRMq6AThRcNbRlcCllruOjfa1myqFQyJYxAARKwtOrGGaEipgKbDIVLljmz66ykp/RdxLhoHeSvb+IcmCdkrGOKgl540+1WnOk0LdBHhoDCjBSlli8j55CrMZczV//vOsirlxUC2iECURjZBBq5DnDtEKJyEHardz+Cot0WJlJZ1an09uczAU8TzZN9vgePJhck0p7r/s8os726/MHlubnf9bMxVIr9ZCvCn4crlXAAAAABJRU5ErkJggg=="},"save_green":{"w":28,"h":31,"src":"iVBORw0KGgoAAAANSUhEUgAAABwAAAAfCAYAAAD0ma06AAABzklEQVR42sWWsW7CMBCG/0RR8gRdEahCShbgETIxd+EJOiF1qBg69AEqtQNTVR6CpUtVicmPAFWlUHUAde0DoAzFHeCCnTi206b0Fi5n5z7fne+IA8aAfsxxDJkxxyU9WSRIFom0Tjayq3R6Xr4sC/7JNroYZTZP3BB1o8xB1I0ke369TFRgUdyyBVW0oi4eQoSEnRBhJywFenmnYmQiRLTXGmG+lgTSpbqKuPka6tKbTyv9cs4LKS1Lq3PsttgBAaAfc7q+4/sxMGPOj5wa/PxDhD4439xUem/9NrPe2+oxTO7a8P0A55evclvUATCJDHSvsU5i5SnLZDWPLVFcAQTQjFgGFUHDdAAAmARTSac9JjB1jjKlzYjBCWTIE6bZuqg30n0WAmaAcv0sVTn/jXxtNcOboqsCa6T6Whcuze4mxmhGLEujKB+BWbe5NIUI6cIM0wEa6aFGJv3k0YDjljWsW2oBbp4rNr5qktRfQ00fiv1FTulZpVOEn2e6Gm7LU7qax9YnF2E2Y87765rlZ5unG8qtgBkhlEbbIa6NkJy0ekyqj6jb/1tUSGlVp0agzQysFfhwe1qyXPyOcqw/rQ4bh1fvmNy191YfHEeUb/wp97RSlGQ4AAAAAElFTkSuQmCC"}};

  // JTool 的 sWalljumpLDefault_0.png 贴右缘，sWalljumpRDefault_0.png 贴左缘，二者并非镜像。
  // https://github.com/patrickgh3/jtool/tree/master/source.gmx/sprites/images
  /*
   * The MIT License (MIT) — JTool
   * Copyright (c) 2015 Patrick Traynor
   *
   * Permission is hereby granted, free of charge, to any person obtaining a copy
   * of this software and associated documentation files (the "Software"), to deal
   * in the Software without restriction, including without limitation the rights
   * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
   * copies of the Software, and to permit persons to whom the Software is
   * furnished to do so, subject to the following conditions:
   *
   * The above copyright notice and this permission notice shall be included in all
   * copies or substantial portions of the Software.
   *
   * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
   * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
   * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
   * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
   * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
   * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
   * SOFTWARE.
   */
  BG_SCENE.walljump_l = { w: 32, h: 32, src: 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAADlklEQVR4nMWX34tVVRTH1/55ft4z914hTSOzmnKcyR+ITg/SLymHpinMmUElFLShAX8i+Osty0DxKUGCXqKXHoyooKdCUuz/+rbWut4zmj7uQws+HO6959z9PXuvvdZ3E6WIKS/AkUG1YGCtQTgWUL1vBIqvEezQCO0j5qtaQJLxaVcQQDMexhPCvEd5OaD3CQkqwA2UtTicC4kEvOAE0NkS7kiG4kJE77RDs0SCCvDPK2sx6YQ0AswImJ/7iL83qM57NMskUJxUELYb4aln0gr4ZYC4ElF/QIJG2Kzo99kbJHQo4G4f4WUS2vDrFcQvIopZEii7VXYk4NsGZocHWRLaCJsU5HMWxXEPFgB7qQLtC4kF3OiBVkvQRgv9/Oj38SxkU8xhj/CwD/PbAOmT8JueJiIdyVsBfVMpIiK+qsD9PYD5YQLpl4BnwPzKf35vCGMIPPBThC1831/D0XIlF/D9BOy9gU6xW4yw3rQDS4XMtxq4pQjzEy/Bl3UHAj4vEJc8ihMe+bkASbzHBUR5+4UMZpor5hZe/w02rQC3jwfeQaje4Tqw4pAvWFTDqAK0HO/lQSf9OD8QdycS4I5mAkoemCEWQL2PFZRXghYgW/B0vxXb5KwPKGkE5OejALmOo3dQQX2Nu+L+0RtLYppHezOpAF5fQda5/c7VCpqjBs2n1E77+I6kAsZ/JleJNimZZpFL85z/nwRwlheciLSVq9+LJLRRLVuhIwGlEUBvcq2fDeqGJB8kL8aRnY5CegFtl3uPC1E1mvby4po7kh3CW5XcciYk2obbrNCus7y1n7KCCspmjYDqrNcaIbXCHggJK2HfCDDv8j5fymEPZpCmI81HBa5TEFd5q17PEa4WMJerDkrx19yM7g7g57n4TJMw+t0rsPs9/IMB7J/csL7rohndbrTThZdIePY9fwxGHVM6Z3IBP07A3WdfyCZUzKh4gLEfaJPzo0ytm3qHVAJolxf47YaI//SRrwZ1P+KCHvcCjWG3VPH2XGTDcjOlgLejADfPSbYSUB6yyD9zWnz+a0jEL5rNvGPudJEDfGUBVOwhQZ2w39CK0KUIM0ZQ69aJAIlsRkE8GSFngrGAeo4ExFNRzxCdCZAIryiIr68JkNNSdTUg3u+PEjFZDuwJwhPdzj2nqBPSBORzYn2JHdMZLtHT7Iy4YEmTSjK+OVUKTwiwjaJbUgTUH5IeWt1OpydoI4fZnR7/AorcqGoCvuC+AAAAAElFTkSuQmCC' };
  BG_SCENE.walljump_r = { w: 32, h: 32, src: 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAADlUlEQVR4nMWX24tcRRDGq/p2bjNnZ0bQeMEYNZd1V5MgcX0I3oJmybqGmN0lCaKgLi4kxiCYmDevoPikIIIv4osPEVEhT0owov/XZ1VN5kzW5LGHFPymmZkz0193V1d/TTQf4InRrDKcY8TXI5oXWaG0h+BGrNAk+JOeAm3zxMEIWgzgQIgrAfWliP5xUkyAHxrTOFUqsDZLPOBB52v40wWq9xP65zzadVJMQLjXmMZur8DaTAH+eYD0e4vmQkC7QQql3QbiE6zc8ptsvZuAX4ZImwm9l0ixiDsN+7x4nJQZCrgyQHyYlC7CPQbSOwnVEilUfFXPSMDXLXh/ADlSuoj3GyiXHao3AkQA3MUGdDgqGQV80Qdt1aD7nI6sG91kFop54VRA/GcA/m2I/En4ed8SkU6XnYABN4aKSI8a8H8NwT/MbROZR4DMAP8qf35tBGaCdHwLcZc89+fIliu/gO/n4K4NbYr9WoIL3HWsFbLcx/DrCfyTLMFHvRkIeLtCWg+o3gwo34vQxLtZQNLRrxbgBamYu2T9dzglnwB/WDreT2iekzqw6VGuOjSjZAKsHD+lSRcmI0d60il5evdnCtTSsUAigPqvGKg/jFaAXCWdPpO6ae8dNaBtligvJAjd+/4JA72P5VQ8Mh6xJibfqMbZBegaC9173zPQnmG0r1I37ZPvswu4zZ9Zh+2alOblcGcEsGR5JYlI+6T6PUhKF82GU6BtdgFcswJ6Wmr9UjQ3pPmgeTGJ4lxSoG12AaRT/YIUomY87fUHU3ekO0S2KvmNQoG2WcI/5qbrLKMO806x74olVtCcD1YjtFa4ozFvJeQBg5+XMrtewp0ooIeOHj4m7i4DaUu26mcl4uUKfKmZQSn+VA6jK0OEFSk+C6SMxQUD7khA+HsI94ccWN/N4jD6prWTLj5Eyu2fuTocn5jqHbIL+HEO/rr4QjGhakbVA0z8wOQZerkw66beIa+Ag3LCXR0h/TtAuRXN/agLutkLtCxuqZHtuVaCv8wt4NkEvyJJthlRn3QoX/NWfP5vSNQv8k4H/nYGOaAvIoCqQ6SYEw47OhG2FHGRlbF1m4UAjWLRQHorQe8EEwG9ZVKQzia7Q8xMgEZ8xEDaOxWgt6XmckS6PrBEzCvg0PbK5u82zAlZAso9sXdRHNO7UqIXxBlJwdJDSsjTP5+ttwlwrWFbUgX0jpFdWv0Bbzdo1svsgaBk6f8/WYSoW4yH1D0AAAAASUVORK5CYII=' };
  // JTool 规格的半透明水格：深蓝、浅蓝沿用默认色，第三种用中性灰区分。
  BG_SCENE.water = { w: 32, h: 32, src: 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAALklEQVR42u3OMQEAAAQAMCRTWzpieLYEy+6deFTxTEBAQEBAQEBAQEBAQEBA4ADWqgJ4ze7bXwAAAABJRU5ErkJggg==' };
  BG_SCENE.water2 = { w: 32, h: 32, src: 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAMElEQVR42u3OQQEAQAQAMK6YnKJId2L4bAmW1X/i0ItjAgICAgICAgICAgICAgICC2FTAtAyay1yAAAAAElFTkSuQmCC' };
  BG_SCENE.water3 = { w: 32, h: 32, src: 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAALklEQVR42u3OQQEAAAQEMCS/WtqJ4bMlWCfZejT1TEBAQEBAQEBAQEBAQEBA4ADnhwJ5obu2JgAAAABJRU5ErkJggg==' };

  const BG_SCENE_SCHEDULE = [
    // Clouds drifting across upper/mid sky
    { kind: 'cloud', pose: 'cloud_classic', mode: 'r', top: '11%', dur: 38, delay: -6, dy: -8, scale: 2, alpha: 0.36 },
    { kind: 'cloud', pose: 'cloud_classic', mode: 'l', top: '24%', dur: 44, delay: -22, dy: 6, scale: 2, alpha: 0.30 },
    { kind: 'cloud', pose: 'cloud_smile', mode: 'r', top: '17%', dur: 34, delay: -15, dy: -10, scale: 2, alpha: 0.38 },
    { kind: 'cloud', pose: 'cloud_classic', mode: 'l', top: '62%', dur: 46, delay: -31, dy: 8, scale: 1.75, alpha: 0.28 },
    // Kid in 6 distinct authentic poses!
    { kind: 'kid', pose: 'kid_run1', mode: 'r', top: '32%', dur: 25, delay: -3, dy: -14, scale: 2, alpha: 0.44 },
    { kind: 'kid', pose: 'kid_jump', mode: 'l', top: '42%', dur: 27, delay: -12, dy: -22, scale: 2, alpha: 0.44 },
    { kind: 'kid', pose: 'kid_run2', mode: 'l', top: '54%', dur: 26, delay: -19, dy: 12, scale: 2, alpha: 0.42 },
    { kind: 'kid', pose: 'kid_idle', mode: 'r', top: '70%', dur: 32, delay: -8, dy: -10, scale: 2, alpha: 0.40 },
    { kind: 'kid', pose: 'kid_fall', mode: 'up', left: '26%', dur: 24, delay: -14, dx: 18, rot: 10, scale: 2, alpha: 0.42 },
    { kind: 'kid', pose: 'kid_slide', mode: 'up', left: '78%', dur: 28, delay: -5, dx: -16, rot: -8, scale: 2, alpha: 0.40 },
    // Iconic IWBTG big apple trees!
    { kind: 'tree', pose: 'tree_apple', mode: 'up', left: '12%', dur: 36, delay: -9, dx: 12, rot: 4, scale: 0.55, alpha: 0.34 },
    { kind: 'tree', pose: 'tree_apple', mode: 'up', left: '84%', dur: 40, delay: -24, dx: -14, rot: -4, scale: 0.62, alpha: 0.34 },
    // Iconic IWBTG tiles/bricks (grass, dirt, castle, metal)!
    { kind: 'brick', pose: 'brick_grass', mode: 'up', left: '38%', dur: 27, delay: -18, dx: -12, rot: 8, scale: 1.25, alpha: 0.38 },
    { kind: 'brick', pose: 'brick_dirt', mode: 'up', left: '56%', dur: 30, delay: -4, dx: 14, rot: -10, scale: 1.25, alpha: 0.36 },
    { kind: 'brick', pose: 'brick_castle', mode: 'up', left: '68%', dur: 29, delay: -21, dx: -10, rot: 12, scale: 1.25, alpha: 0.36 },
    { kind: 'brick', pose: 'brick_metal', mode: 'up', left: '20%', dur: 31, delay: -11, dx: 16, rot: -8, scale: 1.15, alpha: 0.34 },
    { kind: 'brick', pose: 'brick_grass', mode: 'r', top: '80%', dur: 36, delay: -27, dy: -8, scale: 1.25, alpha: 0.36 },
    { kind: 'vine', pose: 'walljump_l', mode: 'up', left: 'calc(100% - 32px)', dur: 34, delay: -22, scale: 1, alpha: 0.48 },
    { kind: 'vine', pose: 'walljump_r', mode: 'up', left: '47%', dur: 38, delay: -10, scale: 1, alpha: 0.42 },
    { kind: 'water', pose: 'water', mode: 'up', left: 'calc(100% - 32px)', dur: 34, delay: -10, scale: 1, alpha: 0.40 },
    { kind: 'water', pose: 'water2', mode: 'l', top: 'calc(100% - 32px)', dur: 39, delay: -14, scale: 1, alpha: 0.40 },
    { kind: 'water', pose: 'water3', mode: 'l', top: 'calc(100% - 32px)', dur: 39, delay: -22, scale: 1, alpha: 0.40 },
    // Classic IWBTG killer spikes (up / down / left / right)!
    { kind: 'spike', pose: 'spike_up', mode: 'up', left: '31%', dur: 25, delay: -7, dx: 10, rot: 0, scale: 1.15, alpha: 0.40 },
    { kind: 'spike', pose: 'spike_down', mode: 'up', left: '62%', dur: 27, delay: -16, dx: -12, rot: 0, scale: 1.15, alpha: 0.38 },
    { kind: 'spike', pose: 'spike_right', mode: 'r', top: '48%', dur: 29, delay: -13, dy: -10, scale: 1.15, alpha: 0.38 },
    { kind: 'spike', pose: 'spike_left', mode: 'l', top: '74%', dur: 31, delay: -25, dy: 10, scale: 1.15, alpha: 0.38 },
    // Classic IWBTG SAVE blocks (red unlit & green saved, integer 1x/2x pixel scale for razor-sharp SAVE text)!
    { kind: 'save', pose: 'save_red', mode: 'up', left: '44%', dur: 28, delay: -6, dx: 12, rot: 5, scale: 2, alpha: 0.40 },
    { kind: 'save', pose: 'save_green', mode: 'up', left: '74%', dur: 32, delay: -19, dx: -12, rot: -5, scale: 2, alpha: 0.40 },
    { kind: 'save', pose: 'save_red', mode: 'l', top: '36%', dur: 35, delay: -14, dy: 10, scale: 1, alpha: 0.36 },
  ];

  function buildAtmosphere() {
    const layer = document.createElement('div');
    layer.className = 'df-atmosphere';
    layer.setAttribute('aria-hidden', 'true');

    for (const item of BG_SCENE_SCHEDULE) {
      const sprite = BG_SCENE[item.pose];
      if (!sprite) continue;
      const w = Math.round(sprite.w * item.scale);
      const h = Math.round(sprite.h * item.scale);
      const mote = document.createElement('span');
      const isHoriz = item.mode === 'r' || item.mode === 'l';
      mote.className = 'df-atmo-mote'
        + (isHoriz ? ` is-horiz-${item.mode}` : '')
        + (item.mode === 'l' && item.kind === 'kid' ? ' is-flipped' : '');
      mote.dataset.dfKind = item.kind;
      mote.dataset.dfPose = item.pose;
      mote.style.setProperty('--df-w', `${w}px`);
      mote.style.setProperty('--df-h', `${h}px`);
      mote.style.setProperty('--df-dur', `${item.dur}s`);
      mote.style.setProperty('--df-delay', `${item.delay}s`);
      mote.style.setProperty('--df-particle-alpha', String(item.alpha));
      if (isHoriz) {
        mote.style.setProperty('--df-top', item.top);
        mote.style.setProperty('--df-drift-y', `${item.dy || 0}px`);
      } else {
        mote.style.setProperty('--df-left', item.left);
        mote.style.setProperty('--df-drift-x', `${item.dx || 0}px`);
        mote.style.setProperty('--df-drift-rot', `${item.rot || 0}deg`);
      }
      const img = document.createElement('img');
      img.alt = '';
      img.width = w;
      img.height = h;
      img.decoding = 'async';
      img.draggable = false;
      img.src = `data:image/png;base64,${sprite.src}`;
      mote.append(img);
      layer.append(mote);
    }

    const apples = [
      { left: '8%', size: 20, dur: 22, delay: -4, dx: 18, rot: 14, alpha: 0.24 },
      { left: '48%', size: 18, dur: 26, delay: -15, dx: -16, rot: -12, alpha: 0.22 },
      { left: '91%', size: 20, dur: 24, delay: -10, dx: -12, rot: 10, alpha: 0.24 },
    ];
    const apple = createAppleSvg(false);
    for (const item of apples) {
      const mote = document.createElement('span');
      mote.className = 'df-atmo-mote';
      mote.dataset.dfKind = 'apple';
      mote.dataset.dfPose = 'cherry';
      mote.style.setProperty('--df-left', item.left);
      mote.style.setProperty('--df-w', `${item.size}px`);
      mote.style.setProperty('--df-h', `${Math.round((item.size * SPRITE_H) / SPRITE_W)}px`);
      mote.style.setProperty('--df-dur', `${item.dur}s`);
      mote.style.setProperty('--df-delay', `${item.delay}s`);
      mote.style.setProperty('--df-drift-x', `${item.dx}px`);
      mote.style.setProperty('--df-drift-rot', `${item.rot}deg`);
      mote.style.setProperty('--df-particle-alpha', String(item.alpha));
      mote.append(apple.parentNode ? apple.cloneNode(true) : apple);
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

  function triggerAppleTease(badge) {
    if (!badge || !isMotionActive()) return;
    if (badge.classList.contains('is-teasing')) {
      badge.classList.remove('is-teasing');
      void badge.offsetWidth;
    }
    badge.classList.add('is-teasing');
    badge.addEventListener('animationend', endAppleTease, { once: true });
  }

  function endAppleTease(event) {
    event.currentTarget.classList.remove('is-teasing');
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
      if (bloodParticles.length) drawBloodFrame();
    }
  }

  function showBloodPopover() {
    if (!bloodCanvas?.isConnected || typeof bloodCanvas.showPopover !== 'function') return;
    try {
      const open = bloodCanvas.matches(':popover-open');
      if (open && document.querySelector('dialog:modal')) {
        bloodCanvas.hidePopover();
        bloodCanvas.showPopover();
      } else if (!open) {
        bloodCanvas.showPopover();
      }
    } catch {
      // Ignore environments without Popover API support.
    }
  }

  function hideBloodPopover() {
    if (!bloodCanvas || typeof bloodCanvas.hidePopover !== 'function') return;
    try {
      if (bloodCanvas.matches(':popover-open')) {
        bloodCanvas.hidePopover();
      }
    } catch {
      // Ignore already-closed or detached popover.
    }
  }

  // 连点时在原帧上追加，下一次物理步进才清除累积范围；分数 DPR 留一像素余量。
  function clearBloodPixels() {
    if (bloodLeft === Infinity) return;
    const pad = Math.ceil(1 / bloodDpr);
    bloodCtx.clearRect(
      bloodLeft - pad, bloodTop - pad,
      bloodRight - bloodLeft + 2 * pad, bloodBottom - bloodTop + 2 * pad,
    );
    bloodLeft = bloodTop = Infinity;
    bloodRight = bloodBottom = -Infinity;
  }

  function clearBlood() {
    if (bloodRaf !== null) {
      cancelAnimationFrame(bloodRaf);
      bloodRaf = null;
    }
    bloodEmitters.length = 0;
    bloodParticles.length = 0;
    bloodLastTime = 0;
    bloodAccum = 0;
    clearBloodPixels();
    if (bloodCanvas) {
      delete bloodCanvas.dataset.dfBloodActive;
      hideBloodPopover();
    }
  }

  // 还原 YoYoYo_Engine objBlood 36 向放射与重力抛物线，并限定在点击点周围小范围喷溅
  function emitBloodWave(x, y, count, maxRadius = BLOOD_CLICK_RADIUS) {
    const overflow = bloodParticles.length + count - MAX_BLOOD_PARTICLES;
    if (overflow > 0) bloodParticles.splice(0, overflow);
    const first = bloodParticles.length;
    for (let i = 0; i < count; i += 1) {
      const angle = Math.floor(Math.random() * 36) * (Math.PI / 18);
      const speed = 0.65 + Math.random() * 2.55;
      const gravity = 0.11 + Math.random() * 0.14;
      const vx = Math.cos(angle) * speed;
      const vy = -Math.sin(angle) * speed + gravity;
      bloodParticles.push({
        ox: x,
        oy: y,
        x: x + vx,
        y: y + vy,
        vx,
        vy,
        gravity,
        maxRadius,
        shape: Math.floor(Math.random() * 3),
        age: 1,
        maxAge: 24 + Math.floor(Math.random() * 14),
      });
    }
    return first;
  }

  function stepBloodPhysics() {
    let live = 0;
    for (let i = 0; i < bloodParticles.length; i += 1) {
      const p = bloodParticles[i];
      p.vy += p.gravity;
      p.x += p.vx;
      p.y += p.vy;
      p.age += 1;
      const dx = p.x - p.ox;
      const dy = p.y - p.oy;
      if (
        p.age >= p.maxAge
        || (dx * dx + dy * dy) > p.maxRadius * p.maxRadius
        || p.x < -16
        || p.x > bloodWidth + 16
        || p.y > bloodHeight + 16
      ) {
        continue;
      }
      bloodParticles[live++] = p;
    }
    bloodParticles.length = live;
    for (let i = bloodEmitters.length - 1; i >= 0; i -= 1) {
      const emitter = bloodEmitters[i];
      emitBloodWave(emitter.x, emitter.y, emitter.perStep, emitter.maxRadius);
      emitter.stepsLeft -= 1;
      if (emitter.stepsLeft <= 0) {
        bloodEmitters.splice(i, 1);
      }
    }
  }

  // 1:1 复刻 sprBlood_0 (2x1), sprBlood_1 (1x1), sprBlood_2 (3px L 血滴), 纯 #ff0000
  function drawBloodFrame(first = 0) {
    bloodCtx.fillStyle = BLOOD_COLOR;
    const s = BLOOD_PIXEL;
    for (let i = first; i < bloodParticles.length; i += 1) {
      const p = bloodParticles[i];
      const ageFadeStart = p.maxAge * 0.65;
      const ageAlpha = p.age <= ageFadeStart
        ? 1
        : Math.max(0, 1 - (p.age - ageFadeStart) / (p.maxAge - ageFadeStart));
      const dist = Math.hypot(p.x - p.ox, p.y - p.oy);
      const distFadeStart = p.maxRadius * 0.68;
      const distAlpha = dist <= distFadeStart
        ? 1
        : Math.max(0, 1 - (dist - distFadeStart) / (p.maxRadius - distFadeStart));
      const alpha = Math.min(ageAlpha, distAlpha);
      if (alpha <= 0) continue;
      bloodCtx.globalAlpha = alpha;
      const px = Math.round(p.x);
      const py = Math.round(p.y);
      bloodLeft = Math.min(bloodLeft, px);
      bloodTop = Math.min(bloodTop, py);
      bloodRight = Math.max(bloodRight, px + s * 2);
      bloodBottom = Math.max(bloodBottom, py + s * 2);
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
    if (!bloodLastTime) bloodLastTime = timestamp;
    const delta = Math.min(60, Math.max(0, timestamp - bloodLastTime));
    bloodLastTime = timestamp;
    bloodAccum += delta;
    if (bloodAccum < BLOOD_STEP_MS) {
      bloodRaf = requestAnimationFrame(tickBlood);
      return;
    }
    while (bloodAccum >= BLOOD_STEP_MS) {
      stepBloodPhysics();
      bloodAccum -= BLOOD_STEP_MS;
    }
    if (!bloodEmitters.length && !bloodParticles.length) {
      clearBlood();
      return;
    }
    clearBloodPixels();
    drawBloodFrame();
    bloodRaf = requestAnimationFrame(tickBlood);
  }

  function spawnKidBlood(
    x,
    y,
    steps = BLOOD_CLICK_STEPS,
    perStep = BLOOD_CLICK_PER_STEP,
    maxRadius = BLOOD_CLICK_RADIUS,
  ) {
    if (!mounted || document.hidden || !bloodCtx || !isMotionActive()) return;
    ensureBloodCanvasSize();
    if (steps > 1) {
      if (bloodEmitters.length >= Math.ceil(MAX_BLOOD_PARTICLES / BLOOD_CLICK_PER_STEP)) bloodEmitters.shift();
      bloodEmitters.push({ x, y, stepsLeft: steps - 1, perStep, maxRadius });
    }
    // 按下只画这一波；旧粒子的物理时钟只由动画帧推进，连点不会加速消耗寿命。
    const first = emitBloodWave(x, y, perStep, maxRadius);
    showBloodPopover();
    drawBloodFrame(first);
    if (bloodRaf === null) {
      bloodCanvas.dataset.dfBloodActive = 'true';
      bloodLastTime = 0;
      bloodAccum = 0;
      bloodRaf = requestAnimationFrame(tickBlood);
    }
  }

  function onWindowResize() {
    if (mounted && (bloodEmitters.length || bloodParticles.length)) {
      ensureBloodCanvasSize();
    }
  }

  function onPress(x, y, target) {
    const apple = target.closest('.df-apple-badge');
    if (apple) {
      triggerAppleTease(apple);
      const rect = apple.getBoundingClientRect();
      spawnKidBlood(
        rect.left + rect.width / 2,
        rect.top + rect.height / 2,
        BLOOD_APPLE_STEPS,
        BLOOD_APPLE_PER_STEP,
        BLOOD_APPLE_RADIUS,
      );
      return;
    }

    spawnKidBlood(x, y);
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
      if (note.textContent !== verdicts[i]) note.textContent = verdicts[i];
    }
  }

  function observeStatusCards() {
    const host = document.getElementById('status-cards');
    if (!host || cardObserver) return;
    cardObserver = new MutationObserver(() => {
      if (mounted) decorateStatusCards();
    });
    cardObserver.observe(host, { childList: true });
  }

  function placeFooter(page) {
    if (!pageFooter) return;
    const hidden = !footerPages.has(page);
    if (pageFooter.hidden !== hidden) pageFooter.hidden = hidden;
    if (hidden) return;
    const host = document.getElementById(page);
    if (host && host.lastElementChild !== pageFooter) host.append(pageFooter);
  }

  function refreshCopyAndMotion(page) {
    syncSpriteTimer();
    const lead = textOf('footerLead');
    if (footerLead.textContent !== lead) footerLead.textContent = lead;
    const title = textOf('appleTitle');
    if (brandApple && brandApple.title !== title) brandApple.title = title;
    if (loginApple && loginApple.title !== title) loginApple.title = title;
    if (headerApple && headerApple.title !== title) headerApple.title = title;
    decorateStatusCards();
    placeFooter(page);
  }

  function cleanup() {
    mounted = false;
    clearBlood();
    if (frameTimer !== null) {
      window.clearInterval(frameTimer);
      frameTimer = null;
    }
    cardObserver?.disconnect();
    cardObserver = null;
    motionMedia?.removeEventListener?.('change', syncSpriteTimer);
    motionMedia = null;
    document.removeEventListener('visibilitychange', syncSpriteTimer);
    window.removeEventListener('resize', onWindowResize);
    atmosphere?.remove();
    bloodCanvas?.remove();
    topChrome?.remove();
    brandApple?.remove();
    loginApple?.remove();
    pageFooter?.remove();
    document.querySelectorAll('.df-rating-verdict').forEach((node) => node.remove());
    atmosphere = null;
    bloodCanvas = null;
    bloodCtx = null;
    bloodWidth = 0;
    bloodHeight = 0;
    bloodDpr = 1;
    topChrome = null;
    brandApple = null;
    loginApple = null;
    headerApple = null;
    pageFooter = null;
    footerLead = null;
    animatedSprites = [];
    currentContext = null;
    frameIndex = 0;
  }

  return {
    press: onPress,
    mount(context) {
      if (mounted) cleanup();
      mounted = true;
      currentContext = context;
      motionMedia = window.matchMedia('(prefers-reduced-motion: reduce)');
      motionMedia.addEventListener?.('change', syncSpriteTimer);

      atmosphere = buildAtmosphere();
      context.body.prepend(atmosphere);

      bloodCanvas = document.createElement('canvas');
      bloodCanvas.className = 'df-blood-canvas';
      bloodCanvas.setAttribute('aria-hidden', 'true');
      if (typeof bloodCanvas.showPopover === 'function') {
        bloodCanvas.setAttribute('popover', 'manual');
      }
      bloodCtx = bloodCanvas.getContext?.('2d') || null;
      context.body.append(bloodCanvas);
      if (bloodCtx && isMotionActive()) ensureBloodCanvasSize();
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

      pageFooter = document.createElement('footer');
      pageFooter.className = 'df-page-footer';
      footerLead = document.createElement('strong');
      pageFooter.append(footerLead);

      document.addEventListener('visibilitychange', syncSpriteTimer);

      observeStatusCards();
      refreshCopyAndMotion(context.page);
    },
    update(context) {
      if (!mounted) return;
      currentContext = context;
      refreshCopyAndMotion(context.page);
    },
    unmount() {
      cleanup();
    },
  };
})();
