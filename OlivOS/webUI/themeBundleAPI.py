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
import os
import re
import stat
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


LIBRARY_NAME = 'themes'
TOKEN_NAME_RE = re.compile(r'^--[a-z0-9-]+$')
TOKEN_FORBIDDEN_RE = re.compile(r'url\s*\(|@import|expression\s*\(', re.I)
SUPPORTED_API_VERSIONS = (1,)
MAX_THEME_MANIFEST_BYTES = 256 * 1024
MAX_THEME_CSS_BYTES = 2 * 1024 * 1024
MAX_THEME_BEHAVIOR_BYTES = 1024 * 1024
BUILTIN_THEME_IDS = (
    'classic',
    'olivos-avant-garde',
    'fluent',
    'olivos-tech',
    'olivos-neo-brutalism',
    'dashboard',
    'console',
    'dense-ai',
    'dense-ai-plus',
    'tactical-terminal',
    'prts',
    'metro',
    'golden-strawberry',
    'delicious-fruit',
    'lanota',
)


def builtin_theme_ids():
    if SOURCE.is_dir():
        try:
            return tuple(theme['id'] for theme, _css, _behavior in load_themes())
        except ValueError:
            pass
    return BUILTIN_THEME_IDS


def library_root(root=None):
    return (Path(root) if root is not None else Path.cwd()) / LIBRARY_NAME


def ensure_library(root=None):
    path = library_root(root)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(_l10n().t('theme library directory is unavailable: {0}', exc)) from exc
    if not path.is_dir():
        raise ValueError(_l10n().t('theme library directory is unavailable: {0}', path))
    return path


def is_link(path):
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool(getattr(info, 'st_reparse_tag', 0) & 0x20000000)


def read_install_meta(directory):
    path = Path(directory) / 'install.json'
    if is_link(path):
        raise ValueError(_l10n().t('theme library path must not be a symlink: {0}', path))
    if not path.is_file():
        return None
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ValueError(_l10n().t('theme library entry has an invalid install.json: {0}', exc)) from exc
    if size > MAX_THEME_MANIFEST_BYTES:
        raise ValueError(_l10n().t('theme library entry has an invalid install.json: {0}', path))
    try:
        meta = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError(_l10n().t('theme library entry has an invalid install.json: {0}', exc)) from exc
    if not isinstance(meta, dict):
        raise ValueError(_l10n().t('theme library entry has an invalid install.json: {0}', path))
    return meta


def _validate_localized(value, field):
    if not isinstance(value, dict) or not value:
        raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))
    for language, text in value.items():
        if not isinstance(language, str) or not language.strip():
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))
        if not isinstance(text, str) or not text.strip():
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))


def _validate_tokens(group, field):
    if group is None:
        return
    if not isinstance(group, dict):
        raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))
    for name, value in group.items():
        if not isinstance(name, str) or not TOKEN_NAME_RE.match(name):
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))
        if not isinstance(value, str) or TOKEN_FORBIDDEN_RE.search(value):
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))


def validate_manifest(manifest, builtin_ids=None):
    if not isinstance(manifest, dict):
        raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'manifest'))
    theme_id = manifest.get('id')
    if not isinstance(theme_id, str) or not THEME_ID_RE.match(theme_id):
        raise ValueError(_l10n().t('invalid theme id: {0}', theme_id))
    if builtin_ids is not None and theme_id in builtin_ids:
        raise ValueError(_l10n().t('theme id conflicts with a built-in theme: {0}', theme_id))
    order = manifest.get('order')
    if not isinstance(order, int) or isinstance(order, bool):
        raise ValueError(_l10n().t('invalid theme order: {0}', order))
    if manifest.get('scheme') not in ('both', 'light', 'dark'):
        raise ValueError(_l10n().t('invalid theme scheme: {0}', manifest.get('scheme')))
    api_version = manifest.get('apiVersion')
    if (not isinstance(api_version, int) or isinstance(api_version, bool)
            or api_version not in SUPPORTED_API_VERSIONS):
        raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'apiVersion'))
    _validate_localized(manifest.get('name'), 'name')
    _validate_localized(manifest.get('description'), 'description')
    tokens = manifest.get('tokens')
    if tokens is not None:
        if not isinstance(tokens, dict):
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'tokens'))
        for group_name in ('shared', 'light', 'dark'):
            _validate_tokens(tokens.get(group_name), 'tokens.' + group_name)
    preview = manifest.get('preview')
    if preview is not None:
        if not isinstance(preview, dict):
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'preview'))
        for group_name in ('tokens', 'light', 'dark'):
            _validate_tokens(preview.get(group_name), 'preview.' + group_name)
    version = manifest.get('version')
    if version is not None:
        if isinstance(version, bool) or not isinstance(version, (str, int, float)):
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'version'))
        if not str(version).strip() or len(str(version)) > 64:
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'version'))
    min_svn = manifest.get('min_olivos_svn')
    max_svn = manifest.get('max_olivos_svn')
    for field, value in (('min_olivos_svn', min_svn), ('max_olivos_svn', max_svn)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            raise ValueError(_l10n().t('invalid theme manifest field: {0}', field))
    if isinstance(min_svn, int) and isinstance(max_svn, int) and min_svn > max_svn:
        raise ValueError(_l10n().t('invalid theme manifest field: {0}', 'min_olivos_svn'))
    return theme_id


def theme_svn_compatible(manifest, current=None):
    if current is None:
        try:
            import OlivOS
            current = OlivOS.infoAPI.OlivOS_SVN
        except Exception:
            return True
    if not isinstance(current, int):
        return True
    min_svn = manifest.get('min_olivos_svn')
    max_svn = manifest.get('max_olivos_svn')
    if isinstance(min_svn, int) and current < min_svn:
        return False
    if isinstance(max_svn, int) and current > max_svn:
        return False
    return True


def load_library_themes(root=None, errors=None):
    library = library_root(root)
    found = []
    if not library.is_dir():
        return found
    builtin_ids = set(builtin_theme_ids())
    seen = set()
    try:
        directories = sorted(library.iterdir())
    except OSError as exc:
        if errors is not None:
            errors.append(('.', str(exc)))
        return found
    for directory in directories:
        name = directory.name
        if name.startswith('.'):
            continue
        if is_link(directory):
            if errors is not None:
                errors.append((name, _l10n().t('theme library path must not be a symlink: {0}', directory)))
            continue
        if not directory.is_dir():
            continue
        manifest_path = directory / 'theme.json'
        if not manifest_path.is_file():
            if errors is not None:
                errors.append((name, _l10n().t('theme.json missing: {0}', manifest_path)))
            continue
        css_path = directory / 'theme.css'
        behavior_path = directory / 'theme.js'
        meta_path = directory / 'install.json'
        try:
            for asset_path in (manifest_path, css_path, behavior_path, meta_path):
                if is_link(asset_path):
                    raise ValueError(_l10n().t('theme library path must not be a symlink: {0}', asset_path))
            if manifest_path.stat().st_size > MAX_THEME_MANIFEST_BYTES:
                raise ValueError(_l10n().t('theme.json is too large: {0}', name))
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            theme_id = validate_manifest(manifest, builtin_ids=builtin_ids)
            if theme_id != name:
                raise ValueError(_l10n().t('theme id must match its directory name: {0}', name))
            if theme_id in seen:
                raise ValueError(_l10n().t('duplicate theme id'))
            if not theme_svn_compatible(manifest):
                raise ValueError(_l10n().t('theme requires OlivOS SVN {0}', name))
            meta = read_install_meta(directory)
            if css_path.is_file():
                if css_path.stat().st_size > MAX_THEME_CSS_BYTES:
                    raise ValueError(_l10n().t('theme.css is too large: {0}', name))
                css = css_path.read_text(encoding='utf-8').strip()
            else:
                css = ''
            if behavior_path.is_file():
                if behavior_path.stat().st_size > MAX_THEME_BEHAVIOR_BYTES:
                    raise ValueError(_l10n().t('theme.js is too large: {0}', name))
                behavior = behavior_path.read_text(encoding='utf-8').strip()
            else:
                behavior = ''
            theme = dict(manifest)
            theme['origin'] = 'plugin' if meta is not None else 'user'
            if meta is not None:
                source = meta.get('source')
                if isinstance(source, dict):
                    theme['source'] = {
                        key: source[key] for key in ('namespace', 'name') if isinstance(source.get(key), str)
                    }
            found.append((theme, css, behavior))
            seen.add(theme_id)
        except (OSError, ValueError) as exc:
            if errors is not None:
                errors.append((name, str(exc)))
    found.sort(key=lambda item: (item[0]['order'], item[0]['id']))
    return found


def render_bundles_with_library(builtin_bundles=None, root=None, errors=None):
    if builtin_bundles is None:
        builtin_bundles = render_bundles()
    library_themes = load_library_themes(root=root, errors=errors)
    if not library_themes:
        return builtin_bundles
    data = builtin_bundles[0].rstrip('\n') + '\n'
    css = builtin_bundles[1].rstrip('\n') + '\n'
    behaviors = builtin_bundles[2].rstrip('\n') + '\n'
    for theme, theme_css, theme_behavior in library_themes:
        marker = f"/* ===== theme:{theme['id']} ===== */"
        data += marker + '\n'
        data += '(window.OlivOSThemeDefinitions = window.OlivOSThemeDefinitions || []).push(\n'
        data += json.dumps(theme, ensure_ascii=False, indent=2) + '\n'
        data += ');\n\n'
        css += marker + '\n'
        if theme_css:
            css += theme_css + '\n\n'
        if theme_behavior:
            behaviors += marker + '\n'
            behaviors += theme_behavior + '\n\n'
    return data, css, behaviors


def library_signature(root=None):
    library = library_root(root)
    if not library.is_dir():
        return ()
    try:
        directories = sorted(
            item for item in library.iterdir()
            if item.is_dir() and not item.name.startswith('.') and not is_link(item))
    except OSError:
        return ()
    entries = []
    for directory in directories:
        for name in ('theme.json', 'theme.css', 'theme.js', 'install.json'):
            path = directory / name
            try:
                if not is_link(path) and path.is_file():
                    file_stat = path.stat()
                    entries.append((str(path), file_stat.st_mtime_ns, file_stat.st_size))
            except OSError:
                continue
    return tuple(entries)
