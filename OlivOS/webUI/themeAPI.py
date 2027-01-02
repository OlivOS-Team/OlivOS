# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/themeAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   插件主题库的标准化安装、更新、卸载与查询接口
'''

# 主题库固定为相对当前工作目录的 ./themes；插件进程与 WebUI 进程共享文件系统，
# 安装动作在调用进程本地完成，再通过现有 Control 总线通知 WebUI 进程刷新主题资源。

import contextlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from . import resourceAPI, themeBundleAPI

modelName = 'themeAPI'
THEME_ID_RE = themeBundleAPI.THEME_ID_RE
LOCK_TIMEOUT = 5.0


class ThemeAPIError(ValueError):
    pass


class _FallbackL10N:
    @staticmethod
    def t(source, *args):
        return source.format(*args) if args else source


def _l10n():
    module = sys.modules.get('OlivOS.core.L10N.L10NAPI')
    if module is not None and callable(getattr(module, 't', None)):
        return module
    return _FallbackL10N


def resolve_namespace(namespace=None, plugin_event=None):
    if isinstance(namespace, str) and namespace.strip():
        return namespace.strip()
    info = getattr(plugin_event, 'plugin_info', None)
    if isinstance(info, dict):
        value = info.get('namespace')
        if isinstance(value, str) and value.strip():
            return value.strip()
    data = getattr(plugin_event, 'data', None)
    value = getattr(data, 'namespace', None) if data is not None else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    raise ThemeAPIError(_l10n().t('Theme namespace is required'))


def _source_name(plugin_event=None, namespace=None):
    info = getattr(plugin_event, 'plugin_info', None)
    if isinstance(info, dict):
        value = info.get('name')
        if isinstance(value, str) and value.strip():
            return value.strip()
    return namespace


def _load_source(source):
    if isinstance(source, dict):
        manifest = source.get('manifest')
        if not isinstance(manifest, dict):
            raise ThemeAPIError(_l10n().t('Theme manifest is required'))
        css = source.get('css', '')
        behavior = source.get('behavior', '')
        if not isinstance(css, str) or not isinstance(behavior, str):
            raise ThemeAPIError(_l10n().t('Theme source must be a directory or a theme package dictionary'))
        manifest_text = None
    elif isinstance(source, (str, os.PathLike)):
        path = Path(source)
        if not path.is_dir():
            raise ThemeAPIError(_l10n().t('Theme source must be a directory or a theme package dictionary'))
        if themeBundleAPI.is_link(path):
            raise ThemeAPIError(_l10n().t('theme library path must not be a symlink: {0}', path))
        manifest_path = path / 'theme.json'
        css_path = path / 'theme.css'
        behavior_path = path / 'theme.js'
        for asset_path in (manifest_path, css_path, behavior_path):
            if themeBundleAPI.is_link(asset_path):
                raise ThemeAPIError(_l10n().t('theme library path must not be a symlink: {0}', asset_path))
        if not manifest_path.is_file():
            raise ThemeAPIError(_l10n().t('Theme source file is missing: {0}', manifest_path))
        try:
            if manifest_path.stat().st_size > themeBundleAPI.MAX_THEME_MANIFEST_BYTES:
                raise ThemeAPIError(_l10n().t('theme.json is too large: {0}', manifest_path))
            manifest_text = manifest_path.read_text(encoding='utf-8')
        except ThemeAPIError:
            raise
        except (OSError, UnicodeDecodeError) as exc:
            raise ThemeAPIError(_l10n().t('Unable to read theme source: {0}', exc)) from exc
        try:
            manifest = json.loads(manifest_text)
        except ValueError as exc:
            raise ThemeAPIError(_l10n().t('Unable to read theme source: {0}', exc)) from exc
        try:
            if css_path.is_file():
                if css_path.stat().st_size > themeBundleAPI.MAX_THEME_CSS_BYTES:
                    raise ThemeAPIError(_l10n().t('theme.css is too large: {0}', css_path))
                css = css_path.read_text(encoding='utf-8')
            else:
                css = ''
            if behavior_path.is_file():
                if behavior_path.stat().st_size > themeBundleAPI.MAX_THEME_BEHAVIOR_BYTES:
                    raise ThemeAPIError(_l10n().t('theme.js is too large: {0}', behavior_path))
                behavior = behavior_path.read_text(encoding='utf-8')
            else:
                behavior = ''
        except ThemeAPIError:
            raise
        except (OSError, UnicodeDecodeError) as exc:
            raise ThemeAPIError(_l10n().t('Unable to read theme source: {0}', exc)) from exc
    else:
        raise ThemeAPIError(_l10n().t('Theme source must be a directory or a theme package dictionary'))
    return manifest, css, behavior, manifest_text


def _validate_source(manifest, css, behavior, manifest_text):
    try:
        theme_id = themeBundleAPI.validate_manifest(
            manifest, builtin_ids=themeBundleAPI.builtin_theme_ids())
    except ValueError as exc:
        raise ThemeAPIError(str(exc)) from exc
    if not themeBundleAPI.theme_svn_compatible(manifest):
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not compatible with this OlivOS version', theme_id))
    manifest_bytes = len(manifest_text.encode('utf-8')) if manifest_text is not None else len(
        json.dumps(manifest, ensure_ascii=False).encode('utf-8'))
    if manifest_bytes > themeBundleAPI.MAX_THEME_MANIFEST_BYTES:
        raise ThemeAPIError(_l10n().t('theme.json is too large: {0}', theme_id))
    if len(css.encode('utf-8')) > themeBundleAPI.MAX_THEME_CSS_BYTES:
        raise ThemeAPIError(_l10n().t('theme.css is too large: {0}', theme_id))
    if len(behavior.encode('utf-8')) > themeBundleAPI.MAX_THEME_BEHAVIOR_BYTES:
        raise ThemeAPIError(_l10n().t('theme.js is too large: {0}', theme_id))
    return theme_id


@contextlib.contextmanager
def _library_lock(library):
    lock_path = library / '.lock'
    deadline = time.monotonic() + LOCK_TIMEOUT
    acquired = False
    while True:
        try:
            descriptor = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(descriptor)
            acquired = True
            break
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > 30:
                    lock_path.unlink()
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise ThemeAPIError(_l10n().t('Theme library is busy; try again later')) from None
            time.sleep(0.05)
        except OSError as exc:
            raise ThemeAPIError(_l10n().t('Unable to write theme library: {0}', exc)) from exc
    try:
        yield
    finally:
        if acquired:
            try:
                lock_path.unlink()
            except OSError:
                pass


def _write_staging(directory, manifest, manifest_text, css, behavior, meta):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'theme.json').write_text(
        manifest_text if manifest_text is not None else json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8')
    if css.strip():
        (directory / 'theme.css').write_text(css, encoding='utf-8')
    if behavior.strip():
        (directory / 'theme.js').write_text(behavior, encoding='utf-8')
    (directory / 'install.json').write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def _install(source, *, namespace=None, plugin_event=None, proc=None, replace=True,
             require_existing=False, root=None):
    namespace = resolve_namespace(namespace, plugin_event)
    manifest, css, behavior, manifest_text = _load_source(source)
    theme_id = _validate_source(manifest, css, behavior, manifest_text)
    try:
        library = themeBundleAPI.ensure_library(root)
    except ValueError as exc:
        raise ThemeAPIError(str(exc)) from exc
    with _library_lock(library):
        target = library / theme_id
        status = 'installed'
        installed_at = None
        if target.exists() or themeBundleAPI.is_link(target):
            if themeBundleAPI.is_link(target) or not target.is_dir():
                raise ThemeAPIError(_l10n().t(
                    'Theme [{0}] already exists and is not managed by a plugin', theme_id))
            meta_broken = False
            try:
                existing_meta = themeBundleAPI.read_install_meta(target)
            except ValueError:
                existing_meta = None
                meta_broken = True
            if meta_broken:
                if not replace:
                    raise ThemeAPIError(_l10n().t('Theme [{0}] is already installed', theme_id))
                status = 'updated'
            elif existing_meta is None:
                raise ThemeAPIError(_l10n().t(
                    'Theme [{0}] already exists and is not managed by a plugin', theme_id))
            else:
                source_info = existing_meta.get('source')
                existing_namespace = source_info.get('namespace') if isinstance(source_info, dict) else None
                if existing_namespace != namespace:
                    raise ThemeAPIError(_l10n().t('Theme [{0}] is installed by another plugin', theme_id))
                if not replace:
                    raise ThemeAPIError(_l10n().t('Theme [{0}] is already installed', theme_id))
                installed_at = existing_meta.get('installed_at')
                status = 'updated'
        elif require_existing:
            raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
        now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        meta = {
            'apiVersion': manifest['apiVersion'],
            'source': {'namespace': namespace, 'name': _source_name(plugin_event, namespace)},
            'installed_at': installed_at or now,
            'updated_at': now,
        }
        if manifest.get('version') is not None:
            meta['theme_version'] = str(manifest['version'])
        staging = Path(tempfile.mkdtemp(prefix='.install-' + theme_id + '-', dir=str(library)))
        backup = None
        try:
            _write_staging(staging, manifest, manifest_text, css, behavior, meta)
            if target.exists():
                backup = library / ('.backup-' + theme_id + '-' + str(os.getpid()) + '-' + str(time.time_ns()))
                os.replace(target, backup)
            os.replace(staging, target)
        except Exception as exc:
            if backup is not None and backup.exists() and not target.exists():
                try:
                    os.replace(backup, target)
                except OSError:
                    pass
            if staging.exists():
                try:
                    resourceAPI.remove_tree(staging)
                except OSError:
                    pass
            if isinstance(exc, OSError):
                raise ThemeAPIError(_l10n().t('Unable to write theme library: {0}', exc)) from exc
            raise
        else:
            if backup is not None and backup.exists():
                try:
                    resourceAPI.remove_tree(backup)
                except OSError:
                    pass
    notify_changed(proc, status, theme_id, namespace)
    result = {'theme_id': theme_id, 'status': status, 'namespace': namespace,
              'apiVersion': manifest['apiVersion']}
    if manifest.get('version') is not None:
        result['version'] = str(manifest['version'])
    return result


def install(source, *, namespace=None, plugin_event=None, proc=None, replace=True, root=None):
    return _install(
        source, namespace=namespace, plugin_event=plugin_event, proc=proc,
        replace=replace, root=root)


def update(source, *, namespace=None, plugin_event=None, proc=None, root=None):
    return _install(
        source, namespace=namespace, plugin_event=plugin_event, proc=proc,
        replace=True, require_existing=True, root=root)


def uninstall(theme_id, *, namespace=None, plugin_event=None, proc=None, force=False, root=None):
    if not isinstance(theme_id, str) or not THEME_ID_RE.match(theme_id):
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
    if theme_id in themeBundleAPI.builtin_theme_ids():
        raise ThemeAPIError(_l10n().t('Theme [{0}] is built-in and cannot be modified', theme_id))
    library = themeBundleAPI.library_root(root)
    target = library / theme_id
    if themeBundleAPI.is_link(target):
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
    if not target.exists():
        if force:
            return {'theme_id': theme_id, 'status': 'uninstalled'}
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
    if not library.is_dir() or not target.is_dir():
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
    with _library_lock(library):
        if not force:
            try:
                meta = themeBundleAPI.read_install_meta(target)
            except ValueError as exc:
                raise ThemeAPIError(str(exc)) from exc
            resolved = resolve_namespace(namespace, plugin_event)
            source_info = meta.get('source') if isinstance(meta, dict) else None
            meta_namespace = source_info.get('namespace') if isinstance(source_info, dict) else None
            if meta is None:
                raise ThemeAPIError(_l10n().t('Theme [{0}] cannot be uninstalled by a plugin', theme_id))
            if meta_namespace != resolved:
                raise ThemeAPIError(_l10n().t('Theme [{0}] is installed by another plugin', theme_id))
        removing = library / ('.remove-' + theme_id + '-' + str(os.getpid()) + '-' + str(time.time_ns()))
        try:
            os.replace(target, removing)
        except OSError as exc:
            raise ThemeAPIError(_l10n().t('Unable to write theme library: {0}', exc)) from exc
        try:
            resourceAPI.remove_tree(removing)
        except OSError:
            pass
    notify_changed(proc, 'uninstall', theme_id, namespace)
    return {'theme_id': theme_id, 'status': 'uninstalled'}


def _describe(directory, manifest, meta):
    entry = {
        'theme_id': manifest.get('id'),
        'name': manifest.get('name'),
        'description': manifest.get('description'),
        'order': manifest.get('order'),
        'scheme': manifest.get('scheme'),
        'origin': 'plugin' if meta is not None else 'user',
    }
    if manifest.get('version') is not None:
        entry['version'] = str(manifest['version'])
    if isinstance(meta, dict):
        source = meta.get('source')
        if isinstance(source, dict):
            entry['source'] = {
                key: source[key] for key in ('namespace', 'name') if isinstance(source.get(key), str)
            }
        for key in ('installed_at', 'updated_at'):
            if isinstance(meta.get(key), str):
                entry[key] = meta[key]
    return entry


def list_themes(namespace=None, *, root=None):
    library = themeBundleAPI.library_root(root)
    entries = []
    if not library.is_dir():
        return entries
    builtin_ids = set(themeBundleAPI.builtin_theme_ids())
    try:
        directories = sorted(library.iterdir())
    except OSError as exc:
        raise ThemeAPIError(_l10n().t('Unable to read the theme library: {0}', exc)) from exc
    for directory in directories:
        name = directory.name
        if name.startswith('.'):
            continue
        if themeBundleAPI.is_link(directory) or not directory.is_dir():
            continue
        manifest_path = directory / 'theme.json'
        if not manifest_path.is_file() or themeBundleAPI.is_link(manifest_path):
            continue
        if any(themeBundleAPI.is_link(directory / item) for item in ('theme.css', 'theme.js', 'install.json')):
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            theme_id = themeBundleAPI.validate_manifest(manifest, builtin_ids=builtin_ids)
            if theme_id != name:
                continue
            if not themeBundleAPI.theme_svn_compatible(manifest):
                continue
            meta = themeBundleAPI.read_install_meta(directory)
        except (OSError, ValueError):
            continue
        if namespace is not None:
            source_info = meta.get('source') if isinstance(meta, dict) else None
            meta_namespace = source_info.get('namespace') if isinstance(source_info, dict) else None
            if meta_namespace != namespace:
                continue
        entries.append(_describe(directory, manifest, meta))
    entries.sort(key=lambda item: (item.get('order', 0), item.get('theme_id', '')))
    return entries


def get(theme_id, *, root=None):
    if not isinstance(theme_id, str) or not THEME_ID_RE.match(theme_id):
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
    library = themeBundleAPI.library_root(root)
    directory = library / theme_id
    manifest_path = directory / 'theme.json'
    if (themeBundleAPI.is_link(directory) or not directory.is_dir() or
            themeBundleAPI.is_link(manifest_path) or not manifest_path.is_file() or
            any(themeBundleAPI.is_link(directory / item) for item in ('theme.css', 'theme.js', 'install.json'))):
        raise ThemeAPIError(_l10n().t('Theme [{0}] is not installed', theme_id))
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        theme_id_value = themeBundleAPI.validate_manifest(
            manifest, builtin_ids=themeBundleAPI.builtin_theme_ids())
        if theme_id_value != theme_id:
            raise ValueError(_l10n().t('theme id must match its directory name: {0}', theme_id))
        if not themeBundleAPI.theme_svn_compatible(manifest):
            raise ThemeAPIError(_l10n().t('Theme [{0}] is not compatible with this OlivOS version', theme_id))
        meta = themeBundleAPI.read_install_meta(directory)
    except ThemeAPIError:
        raise
    except (OSError, ValueError) as exc:
        raise ThemeAPIError(str(exc)) from exc
    return _describe(directory, manifest, meta)


def notify_changed(proc, operation, theme_id, namespace):
    if proc is None:
        return
    sender = getattr(proc, 'sendControlEvent', None)
    if not callable(sender):
        return
    try:
        sender('send', {
            'target': {'type': 'webUI'},
            'data': {
                'action': 'themes_changed',
                'data': {'operation': operation, 'theme_id': theme_id, 'namespace': namespace},
            },
        })
    except Exception:
        pass


class ProcThemeAPI:
    '''pluginAPI.shallow 上的薄封装：转发到模块级 themeAPI 并自动带上 Proc 通知。'''

    def __init__(self, proc):
        self._proc = proc

    def install(self, source, *, namespace=None, plugin_event=None, replace=True):
        return install(
            source, namespace=namespace, plugin_event=plugin_event,
            proc=self._proc, replace=replace)

    def update(self, source, *, namespace=None, plugin_event=None):
        return update(source, namespace=namespace, plugin_event=plugin_event, proc=self._proc)

    def uninstall(self, theme_id, *, namespace=None, plugin_event=None):
        return uninstall(theme_id, namespace=namespace, plugin_event=plugin_event, proc=self._proc)

    def list(self, namespace=None):
        return list_themes(namespace=namespace)

    def get(self, theme_id):
        return get(theme_id)


list = list_themes
