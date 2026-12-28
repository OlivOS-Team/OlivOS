'use strict';

// 真·浓郁智能的主题自有布局：水印、页面导语与文案全部由本模块创建、
// 更新和销毁；宿主基座只调用 mount/update/unmount。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['dense-ai-plus'] = (() => {
  const pageIntros = {
    dashboard: {
      title: { 'zh-CN': '每一次连接，都有无限可能。', 'en-US': 'Every connection. Endless possibilities.' },
      description: {
        'zh-CN': '运行状态、消息与性能，在此汇聚。',
        'en-US': 'Your runtime, messages and performance, all in one place.',
      },
    },
    performance: {
      title: { 'zh-CN': '洞察每一刻，掌握每一程。', 'en-US': 'See the moment. Understand the whole.' },
      description: {
        'zh-CN': '从实时指标到历史趋势，看见系统的每一次脉动。',
        'en-US': 'Follow every pulse, from live metrics to historical trends.',
      },
    },
    accounts: {
      title: { 'zh-CN': '连接你的世界。', 'en-US': 'Connect your world.' },
      description: {
        'zh-CN': '在一个工作空间，管理每一个平台与账号。',
        'en-US': 'Every platform and account, together in one workspace.',
      },
    },
    logs: {
      title: { 'zh-CN': '每一个事件，都有迹可循。', 'en-US': 'Every event tells a story.' },
      description: {
        'zh-CN': '筛选、检索与追踪，让运行细节清晰可见。',
        'en-US': 'Filter, search and trace to bring the details into focus.',
      },
    },
    terminals: {
      title: { 'zh-CN': '从一行指令，到无限可能。', 'en-US': 'One command. A world of possibilities.' },
      description: {
        'zh-CN': '查看实时输出，与正在运行的服务保持对话。',
        'en-US': 'Follow live output and stay in touch with your running services.',
      },
    },
    plugins: {
      title: { 'zh-CN': '让灵感，成为能力。', 'en-US': 'Turn inspiration into capability.' },
      description: {
        'zh-CN': '发现、配置与管理插件，拓展你的 OlivOS。',
        'en-US': 'Discover, configure and manage plugins to extend your OlivOS.',
      },
    },
    notifications: {
      title: { 'zh-CN': '重要的事，不错过。', 'en-US': 'Stay close to what matters.' },
      description: {
        'zh-CN': '更新、提醒与操作反馈，尽在此处。',
        'en-US': 'Updates, alerts and action results, right here.',
      },
    },
    themes: {
      title: { 'zh-CN': '为工作空间，注入灵感。', 'en-US': 'A little inspiration for your workspace.' },
      description: {
        'zh-CN': '从晨光到夜色，找到属于你的界面。',
        'en-US': 'From first light to late night, make this space yours.',
      },
    },
    settings: {
      title: { 'zh-CN': '一切秩序，尽在掌握。', 'en-US': 'Every detail, tuned to you.' },
      description: {
        'zh-CN': '监听地址、上报入口、语言与运行参数，一站式精细配置。',
        'en-US': 'Fine-tune listeners, ingress endpoints, language and runtime options in one place.',
      },
    },
  };
  const workspaceText = { 'zh-CN': '工作空间', 'en-US': 'Workspace' };

  let atmosphere = null;
  let intro = null;
  let title = null;
  let description = null;
  let workspace = null;

  function render(context) {
    if (!intro) return;
    const copy = pageIntros[context.page];
    intro.hidden = !copy;
    title.textContent = copy ? context.localize(copy.title) : '';
    description.textContent = copy ? context.localize(copy.description) : '';
    workspace.textContent = context.localize(workspaceText);
  }

  return {
    mount(context) {
      atmosphere = document.createElement('div');
      atmosphere.className = 'theme-atmosphere';
      atmosphere.setAttribute('aria-hidden', 'true');
      const watermark = document.createElement('span');
      watermark.textContent = 'OLIVOS';
      atmosphere.append(watermark);

      intro = document.createElement('div');
      intro.className = 'theme-intro';
      const eyebrow = document.createElement('span');
      eyebrow.className = 'theme-intro-eyebrow';
      const divider = document.createElement('span');
      divider.setAttribute('aria-hidden', 'true');
      divider.textContent = '·';
      workspace = document.createElement('span');
      workspace.dataset.i18n = 'workspace';
      eyebrow.append('OlivOS ', divider, ' ', workspace);
      title = document.createElement('h2');
      title.id = 'theme-intro-title';
      description = document.createElement('p');
      description.id = 'theme-intro-description';
      intro.append(eyebrow, title, description);

      context.body.prepend(atmosphere);
      context.pageRoot.prepend(intro);
      render(context);
    },
    update(context) {
      render(context);
    },
    unmount() {
      atmosphere?.remove();
      intro?.remove();
      atmosphere = null;
      intro = null;
      title = null;
      description = null;
      workspace = null;
    },
  };
})();
