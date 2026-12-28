# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/themeBundleAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   从 themes/<id>/ 读取主题定义并渲染 themeData.js / themes.css
'''

# 源码目录是主题的唯一管理入口；本模块既供开发期路由按需生成，也供打包工具写入静态资源。

import json
import re
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent
SOURCE = WEB / 'themes'
THEME_ID_RE = re.compile(r'^[a-z0-9][a-z0-9-]{1,31}$')


class _FallbackL10N:
    '''打包脚本在无 OlivOS 依赖环境中运行时的占位格式化回退。'''

    @staticmethod
    def t(source, *args):
        return source.format(*args) if args else source


def _l10n():
    # 独立打包脚本（embed_webui / bundle_themes）在安装依赖前运行，不能触发 OlivOS 导入；
    # 仅在宿主进程已加载完整 L10NAPI 时复用翻译，避免无依赖环境或旧版 site-packages 干扰。
    module = sys.modules.get('OlivOS.core.L10N.L10NAPI')
    if module is not None and callable(getattr(module, 't', None)):
        return module
    return _FallbackL10N


DATA_HEADER = '''// 由 OlivOS/webUI/themeBundleAPI.py 生成，不要手改。
// 源目录：OlivOS/webUI/themes/<id>/theme.json + theme.css + theme.js
'''
CSS_HEADER = '''/* 由 OlivOS/webUI/themeBundleAPI.py 生成，不要手改。 */
/* 源目录：OlivOS/webUI/themes/<id>/theme.json + theme.css + theme.js */
'''
BEHAVIOR_HEADER = '''// 由 OlivOS/webUI/themeBundleAPI.py 生成，不要手改。
// 源目录：OlivOS/webUI/themes/<id>/theme.js
window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {};
'''


def available():
    return SOURCE.is_dir() and any(SOURCE.glob('*/theme.json'))


def load_themes():
    themes = []
    if not SOURCE.is_dir():
        raise ValueError(_l10n().t('theme source directory is missing'))
    for directory in sorted(SOURCE.iterdir()):
        if not directory.is_dir():
            continue
        manifest = directory / 'theme.json'
        if not manifest.is_file():
            raise ValueError(_l10n().t('theme.json missing: {0}', manifest))
        try:
            theme = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError(_l10n().t('invalid theme.json: {0}: {1}', manifest, exc)) from exc
        theme_id = theme.get('id')
        if theme_id != directory.name or not THEME_ID_RE.match(str(theme_id)):
            raise ValueError(_l10n().t('invalid theme id: {0}', manifest))
        if not isinstance(theme.get('order'), int):
            raise ValueError(_l10n().t('invalid theme order: {0}', manifest))
        if theme.get('scheme') not in ('both', 'light', 'dark'):
            raise ValueError(_l10n().t('invalid theme scheme: {0}', manifest))
        css_path = directory / 'theme.css'
        css = css_path.read_text(encoding='utf-8').strip() if css_path.is_file() else ''
        behavior_path = directory / 'theme.js'
        behavior = behavior_path.read_text(encoding='utf-8').strip() if behavior_path.is_file() else ''
        themes.append((theme, css, behavior))
    if not themes:
        raise ValueError(_l10n().t('no themes found'))
    ids = [theme['id'] for theme, _, _ in themes]
    if len(ids) != len(set(ids)):
        raise ValueError(_l10n().t('duplicate theme id'))
    themes.sort(key=lambda item: (item[0]['order'], item[0]['id']))
    return themes


def render_bundles():
    themes = load_themes()
    data = [DATA_HEADER]
    css = [CSS_HEADER]
    behaviors = [BEHAVIOR_HEADER]
    for theme, theme_css, theme_behavior in themes:
        marker = f"/* ===== theme:{theme['id']} ===== */"
        data.append(marker)
        data.append('(window.OlivOSThemeDefinitions = window.OlivOSThemeDefinitions || []).push(')
        data.append(json.dumps(theme, ensure_ascii=False, indent=2))
        data.append(');\n')
        css.append(marker)
        if theme_css:
            css.append(theme_css + '\n')
        if theme_behavior:
            behaviors.append(marker)
            behaviors.append(theme_behavior + '\n')
    return ('\n'.join(data).rstrip() + '\n',
            '\n'.join(css).rstrip() + '\n',
            '\n'.join(behaviors).rstrip() + '\n')


def write_bundles(directory):
    data, css, behaviors = render_bundles()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'themeData.js').write_text(data, encoding='utf-8', newline='\n')
    (directory / 'themes.css').write_text(css, encoding='utf-8', newline='\n')
    (directory / 'themeBehaviors.js').write_text(behaviors, encoding='utf-8', newline='\n')


def write_split(themes, target):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    for theme, theme_css, theme_behavior in themes:
        marker = f"/* ===== theme:{theme['id']} ===== */"
        data = [DATA_HEADER, marker]
        data.append('(window.OlivOSThemeDefinitions = window.OlivOSThemeDefinitions || []).push(')
        data.append(json.dumps(theme, ensure_ascii=False, indent=2))
        data.append(');\n')
        (target / f"theme-{theme['id']}.js").write_text(
            '\n'.join(data), encoding='utf-8', newline='\n')
        (target / f"theme-{theme['id']}.css").write_text(
            f'/* 由 OlivOS/webUI/themeBundleAPI.py 生成，不要手改。 */\n{marker}\n{theme_css}\n',
            encoding='utf-8',
            newline='\n',
        )
        behavior = [BEHAVIOR_HEADER, marker]
        if theme_behavior:
            behavior.append(theme_behavior + '\n')
        (target / f"theme-{theme['id']}.behavior.js").write_text(
            '\n'.join(behavior), encoding='utf-8', newline='\n')


def source_signature():
    if not SOURCE.is_dir():
        return ()
    entries = []
    for directory in sorted(SOURCE.iterdir()):
        if not directory.is_dir():
            continue
        for name in ('theme.json', 'theme.css', 'theme.js'):
            path = directory / name
            if path.is_file():
                stat = path.stat()
                entries.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(entries)
