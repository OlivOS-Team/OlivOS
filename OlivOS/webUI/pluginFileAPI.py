# -*- encoding: utf-8 -*-
'''
@File      :   pluginFileAPI.py
@License   :   AGPLv3
@Desc      :   WebUI OPK 文件清单、暂存和批量变更
'''

import copy
import hashlib
import importlib.machinery
import importlib.util
import json
import re
import stat
import time
from pathlib import Path, PureWindowsPath
from uuid import UUID, uuid4

from flask import abort, g, jsonify, request

from OlivOS.core.core import opkAPI
try:
    from importlib import metadata
except ImportError:  # Python 3.7
    import importlib_metadata as metadata

from OlivOS.core.info import infoAPI
from . import resourceAPI
from OlivOS.core.L10N import L10NAPI

STAGE_URL = '/api/plugins/upload/stage'
STAGE_TTL = 15 * 60
MAX_STAGE_ITEMS = 64
MAX_STAGE_BYTES = 512 * 1024 * 1024
MAX_STAGE_FILE_BYTES = 100 * 1024 * 1024
MAX_DEPTH = 10
COPY_CHUNK = 64 * 1024


def _stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _stamp(info):
    if info is not None:
        return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return None


def _safe_name(name):
    return (bool(name) and not name.startswith('.') and not name.endswith(('.', ' '))
            and not any(char in '\\/:*?"<>|' or ord(char) < 32 or ord(char) == 127 for char in name)
            and not PureWindowsPath(name).is_reserved())


def _directory(root, path):
    try:
        return not resourceAPI.is_link(root) and resourceAPI.mounted(path, root) and path.is_dir()
    except (FileNotFoundError, NotADirectoryError):
        return False


def _upload_id(value):
    try:
        parsed = UUID(hex=value)
        return parsed.version == 4 and value == parsed.hex
    except (ValueError, AttributeError, TypeError):
        return False


class StageStore:
    """仅回收服务器生成的 UUID 暂存目录；不递归删除外部放入的内容。"""

    def __init__(self, root):
        self.root = root
        self.path = root / 'plugin/tmp/webui-stage'
        self.items = {}

    def _prepare(self):
        path = self.root
        for part in self.path.relative_to(self.root).parts:
            path = path / part
            path.mkdir(exist_ok=True)
            if not _directory(self.root, path):
                raise ValueError(L10NAPI.t('The plugin upload staging directory is unavailable: neither it nor its parent may be a link'))  # noqa: E501

    def _staged_bytes(self):
        # 过期但因文件占用等原因未能回收的暂存仍占用磁盘配额。
        return sum(item['size'] for item in self.items.values())

    def save_with_hash(self, stream):
        self.expire()
        if len(self.items) >= MAX_STAGE_ITEMS:
            raise ValueError(L10NAPI.t(
                'Too many upload files are staged at once (limit {0}); submit or clear the draft first',
                MAX_STAGE_ITEMS))
        remaining = MAX_STAGE_BYTES - self._staged_bytes()
        if remaining <= 0:
            raise ValueError(L10NAPI.t('Upload staging space is full; submit or clear the draft first'))
        self._prepare()
        upload_id = uuid4().hex
        directory = self.path / upload_id
        directory.mkdir()
        path = directory / 'upload.opk'
        max_bytes = min(MAX_STAGE_FILE_BYTES, remaining)
        written = 0
        digest = hashlib.sha256()
        try:
            with path.open('xb') as output:
                while True:
                    chunk = stream.read(COPY_CHUNK)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise ValueError(L10NAPI.t('The uploaded file exceeds the per-file or total staging limit'))
                    output.write(chunk)
                    digest.update(chunk)
        except BaseException:
            # 即使磁盘满或文件被锁定，也保留原始写入错误。
            try:
                self._cleanup(upload_id)
            except OSError:
                pass
            raise
        return upload_id, path, written, digest.hexdigest()

    def save(self, stream):
        upload_id, path, written, _ = self.save_with_hash(stream)
        return upload_id, path, written

    def _cleanup(self, upload_id):
        directory = self.path / upload_id
        if not _directory(self.root, directory):
            return
        path = directory / 'upload.opk'
        info = _stat(path)
        if info is not None and stat.S_ISREG(info.st_mode) and not resourceAPI.is_link(path):
            path.unlink()
        directory.rmdir()

    def active(self):
        now = time.monotonic()
        return {key: item for key, item in self.items.items() if item['deadline'] > now}

    def source(self, item):
        path = self.path / item['upload_id'] / 'upload.opk'
        if (_directory(self.root, path.parent) and _stamp(_stat(path)) == item['stamp']
                and not resourceAPI.is_link(path)):
            return path
        raise ValueError(L10NAPI.t('The staged file was modified or removed; upload it again'))

    def discard(self, upload_id):
        if upload_id not in self.items:
            return False
        self._cleanup(upload_id)
        self.items.pop(upload_id)
        return True

    def _discard_many(self, upload_ids, strict):
        failure = None
        for upload_id in upload_ids:
            try:
                self.discard(upload_id)
            except OSError as error:
                failure = error
        if strict and failure is not None:
            raise failure

    def clear(self, strict=False):
        self._discard_many(list(self.items), strict)

    def expire(self):
        now = time.monotonic()
        self._discard_many([key for key, item in self.items.items() if item['deadline'] <= now], False)

    def clean_residue(self):
        try:
            residues = list(self.path.iterdir()) if _directory(self.root, self.path) else []
        except OSError:
            return  # 暂存不可用不应阻止 WebUI 启动。
        for directory in residues:
            if _upload_id(directory.name):
                try:
                    self._cleanup(directory.name)
                except OSError:
                    # 上次中断遗留的文件可能正被扫描器占用，不影响 WebUI 启动。
                    continue


def _metadata(manifest, namespace):
    return {'namespace': namespace, 'name': manifest.get('name', namespace),
            'version': manifest.get('version', '0'), 'svn': manifest.get('svn', 0)}


def _error_metadata(error, manifest, stem):
    manifest = getattr(error, 'manifest', None) or manifest
    namespace = getattr(error, 'namespace', None) or manifest.get('namespace')
    return _metadata(manifest, namespace if isinstance(namespace, str) and namespace else stem)


def _file_metadata(path, *, packed, fallback):
    manifest = {}
    nested = None
    parse_error = None
    bom_error = False
    try:
        if packed:
            package = opkAPI.inspect_opk(path)
            manifest, namespace, nested = package['manifest'], package['namespace'], package['nested']
        else:
            if _stat(path) is not None and (resourceAPI.is_link(path) or not path.is_file()):
                raise ValueError(L10NAPI.t('app.json must be a regular file, not a link'))
            manifest = opkAPI.load_app_json_file(path)
            namespace, _ = opkAPI.validate_manifest(manifest, fallback)
        metadata = _metadata(manifest, namespace)
    except (OSError, ValueError) as error:
        metadata = _error_metadata(error, manifest, fallback)
        nested = getattr(error, 'nested', None)
        parse_error = str(error)
        bom_error = getattr(error, 'code', None) == 'utf8_bom'
    return dict(metadata, nested=nested, parse_error=parse_error, bom_error=bom_error)


def _duplicates(opks, sources):
    groups = {}
    for packed, items in ((True, opks), (False, sources)):
        for item in items:
            namespace = item['namespace']
            entry = {key: item[key] for key in ('path', 'namespace', 'name', 'version', 'svn', 'loaded')}
            groups.setdefault(namespace.casefold(), []).append(dict(entry, is_opk=packed))
    result = []
    for key, items in sorted(groups.items()):
        if len(items) < 2:
            continue
        namespaces = list(dict.fromkeys(item['namespace'] for item in items))
        result.append({'key': key, 'namespaces': namespaces, 'has_case_conflict': len(namespaces) > 1,
                       'has_source': any(not item['is_opk'] for item in items),
                       'active_path': next((item['path'] for item in items if item['loaded']), None), 'items': items})
    return result


def _scan(host):
    root = host.root / 'plugin/app'
    with host.lock:
        loaded = {(source['is_opk'], source['path']) for source in host.plugin_sources.values()}
        reload_required = bool(host.plugin_files_changed_at)
    folders, sources, opks, tree = [], [], [], []
    stamps = {}

    def walk(directory, depth):
        relative = '' if directory == root else directory.relative_to(root).as_posix()
        parent = relative.rpartition('/')[0]
        manifest = directory / 'app.json'
        manifest_stat = _stat(manifest)
        if manifest_stat is not None:
            metadata = _file_metadata(manifest, packed=False, fallback=directory.name)
            metadata.pop('nested')
            sources.append(dict(metadata, path=relative, parent_dir=parent, loaded=(False, relative) in loaded))
            tree.append((relative, 'source', _stamp(manifest_stat), metadata))
            return
        folders.append({'path': relative, 'opk_count': 0, 'source_count': 0})
        tree.append((relative, 'folder'))
        for path in sorted(directory.iterdir(), key=lambda child: (child.name.casefold(), child.name)):
            if path.name.startswith('.'):
                continue
            name = path.relative_to(root).as_posix()
            info = _stat(path)
            if info is None:
                continue
            if not _safe_name(path.name) or resourceAPI.is_link(path):
                tree.append((name, 'excluded'))
            elif stat.S_ISDIR(info.st_mode) and depth < MAX_DEPTH:
                walk(path, depth + 1)
            elif stat.S_ISREG(info.st_mode) and path.suffix.lower() == '.opk':
                metadata = _file_metadata(path, packed=True, fallback=path.stem)
                stamps[name] = _stamp(info)
                tree.append((name, 'opk', stamps[name], metadata))
                opks.append(dict(metadata, path=name, parent_dir=relative, filename=path.name, size=info.st_size,
                                 loaded=(True, name) in loaded))
            else:
                tree.append((name, stat.S_IFMT(info.st_mode)))

    if _directory(host.root, root):
        walk(root, 0)
    by_folder = {item['path']: item for item in folders}
    for items, key in ((opks, 'opk_count'), (sources, 'source_count')):
        for item in items:
            if item['parent_dir'] in by_folder:
                by_folder[item['parent_dir']][key] += 1
    revision = hashlib.sha256(json.dumps(tree, ensure_ascii=True, sort_keys=True).encode('ascii')).hexdigest()
    result = {'revision': revision, 'folders': folders, 'source_plugins': sources, 'opks': opks,
              'duplicates': _duplicates(opks, sources), 'reload_required': reload_required}
    return result, stamps


def _placement(files, namespace, target):
    errors, existing = [], []
    folders = {item['path'] for item in files['folders']}
    if not isinstance(target, str) or target not in folders:
        errors.append(L10NAPI.t('The upload target must be an existing category directory, not a source plugin directory or link'))  # noqa: E501
    if namespace is None:
        return errors, existing, []
    folded = namespace.casefold()
    for packed, items in ((False, files['source_plugins']), (True, files['opks'])):
        for item in items:
            identities = [item['namespace']]
            if packed:
                identities.append(item['filename'][:-4])
            path = item['path'] or 'plugin/app'
            clashes = dict.fromkeys(name for name in identities if name.casefold() == folded and name != namespace)
            if clashes:
                errors.append(L10NAPI.t(
                    '"{0}" conflicts with existing plugin "{1}" ({2}) case-insensitively; '
                    'namespace and filename must match the existing plugin exactly',
                    namespace, ' / '.join(clashes), path))
            if not packed and item['namespace'] == namespace:
                errors.append(L10NAPI.t(
                    'A source plugin with the same namespace already exists: {0}', path))
            if packed and item['namespace'] == namespace:
                existing.append(item)
            elif (packed and isinstance(target, str) and item['parent_dir'] == target
                  and item['filename'].casefold() == f'{namespace}.opk'.casefold()):
                errors.append(L10NAPI.t(
                    'The target is occupied by an OPK with a different namespace: {0} ({1})',
                    path, item['namespace']))
    options = []
    if isinstance(target, str) and any(item['parent_dir'] != target for item in existing):
        options = list(dict.fromkeys([target, *(item['parent_dir'] for item in existing)]))
    return errors, existing, options


MARKET_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
SPECIFIER_CLAUSE_RE = re.compile(r'^(~=|==|!=|<=|>=|<|>)\s*([^\s,]+)$')


def validate_market_meta(market_meta, *, require_market=False):
    if market_meta is None:
        if require_market:
            raise ValueError(L10NAPI.t('market_meta with sha256 is required for market uploads'))
        return None
    if not isinstance(market_meta, dict):
        raise ValueError(L10NAPI.t('market_meta must be a valid JSON object'))

    normalized = copy.deepcopy(market_meta)
    schema_version = normalized.get('schema_version', 1)
    if type(schema_version) is not int or schema_version != 1:
        raise ValueError(L10NAPI.t('market_meta.schema_version must be 1'))
    normalized['schema_version'] = 1

    if require_market or 'sha256' in normalized:
        sha = normalized.get('sha256')
        if not isinstance(sha, str) or not MARKET_SHA256_RE.fullmatch(sha):
            raise ValueError(L10NAPI.t('market_meta.sha256 must be a 64-character lowercase hex string'))

    if require_market or 'namespace' in normalized:
        ns = normalized.get('namespace')
        if not isinstance(ns, str) or not ns.strip() or len(ns) > 128:
            raise ValueError(L10NAPI.t('market_meta.namespace is invalid'))
        normalized['namespace'] = ns.strip()

    if require_market or 'version' in normalized:
        ver = normalized.get('version')
        if not isinstance(ver, str) or not ver.strip() or len(ver) > 64:
            raise ValueError(L10NAPI.t('market_meta.version is invalid'))
        normalized['version'] = ver.strip()

    if require_market or 'svn' in normalized:
        svn = normalized.get('svn')
        if type(svn) is not int or svn < 0:
            raise ValueError(L10NAPI.t('market_meta.svn must be a non-negative integer'))

    for key, max_len in (('source_id', 64), ('source_name', 120), ('tag', 128), ('asset_name', 132), ('channel', 16)):
        if key in normalized and normalized[key] is not None:
            val = normalized[key]
            if not isinstance(val, str) or len(val) > max_len:
                raise ValueError(L10NAPI.t('market_meta field {0} is invalid', key))

    if 'size' in normalized and normalized['size'] is not None:
        size_val = normalized['size']
        if type(size_val) is not int or size_val <= 0:
            raise ValueError(L10NAPI.t('market_meta.size must be a positive integer'))

    for key in ('min_olivos_svn', 'max_olivos_svn', 'compatible_svn'):
        if key in normalized and normalized[key] is not None:
            svn_num = normalized[key]
            if type(svn_num) is not int or svn_num < 0:
                raise ValueError(L10NAPI.t('market_meta field {0} must be a non-negative integer', key))

    deps = normalized.get('dependencies')
    if deps is not None:
        if not isinstance(deps, dict):
            raise ValueError(L10NAPI.t('market_meta.dependencies must be an object'))
        for dep_key in ('plugins', 'optional_plugins', 'conflicts', 'python'):
            if dep_key in deps and deps[dep_key] is not None:
                items = deps[dep_key]
                if not isinstance(items, list) or any(not isinstance(entry, dict) for entry in items):
                    raise ValueError(L10NAPI.t('market_meta.dependencies.{0} must be a list of objects', dep_key))
    return normalized


def _stage_summary(item, files):
    data = item['summary']
    errors, existing, options = _placement(files, data['namespace'], data['target_dir'])
    errors = data['validation_errors'] + errors
    return dict(data, sha256=item.get('sha256', ''), errors=errors, can_commit=not errors, existing_opks=existing,
                same_dir_overwrite=bool(existing) and not options, placement_options=options)


def _stage_stream(host, stream, filename, target, source='manual', market_meta=None):
    if not isinstance(filename, str) or not filename or not filename.lower().endswith('.opk'):
        raise ValueError(L10NAPI.t('Only .opk files are supported; .zip is not accepted'))
    if not _safe_name(filename):
        raise ValueError(L10NAPI.t('The uploaded .opk filename is invalid; rename it first'))
    if source not in ('manual', 'market'):
        raise ValueError(L10NAPI.t('Invalid upload source'))
    normalized_meta = validate_market_meta(market_meta, require_market=(source == 'market'))
    upload_id, path, size, sha256_hex = host.plugin_stage.save_with_hash(stream)
    data = {'upload_id': upload_id, 'filename': filename, 'target_dir': target, 'source': source,
            'market_meta': normalized_meta, 'namespace': None, 'name': None, 'version': None, 'svn': None,
            'nested': None, 'binary_warnings': [], 'warnings': [], 'validation_errors': [], 'bom_error': False}
    validation_code = None
    try:
        package = opkAPI.inspect_opk(path, require_exact_filename=True, filename=filename)
        manifest = package['manifest']
        data.update(_metadata(package['manifest'], package['namespace']), nested=package['nested'],
                    binary_warnings=package['binary_warnings'], warnings=package['warnings'])
    except (OSError, ValueError) as error:
        validation_code = getattr(error, 'code', None)
        manifest = getattr(error, 'manifest', None) or {}
        data.update(_error_metadata(error, {}, None), nested=getattr(error, 'nested', None),
                    binary_warnings=getattr(error, 'binary_warnings', []), warnings=getattr(error, 'warnings', []),
                    validation_errors=[str(error)], bom_error=validation_code == 'utf8_bom')
    item = {'upload_id': upload_id, 'summary': data, 'deadline': time.monotonic() + STAGE_TTL,
            'stamp': _stamp(path.lstat()), 'size': size, 'sha256': sha256_hex, 'validation_code': validation_code,
            'manifest': {key: manifest.get(key) for key in ('namespace', 'version', 'svn')}}
    for existing in host.plugin_stage.items.values():
        existing_summary = existing.get('summary') or {}
        if (
            existing.get('sha256') == sha256_hex
            and existing_summary.get('filename') == filename
            and existing_summary.get('target_dir') == target
            and existing_summary.get('source') == source
            and existing_summary.get('market_meta') == normalized_meta
        ):
            existing['deadline'] = time.monotonic() + STAGE_TTL
            host.plugin_stage._cleanup(upload_id)
            files, _ = _scan(host)
            return _stage_summary(existing, files)
    host.plugin_stage.items[upload_id] = item
    files, _ = _scan(host)
    return _stage_summary(item, files)


def _stage_file_path(host, path, filename, target='', source='manual', market_meta=None):
    with Path(path).open('rb') as stream:
        return _stage_stream(host, stream, filename, target, source=source, market_meta=market_meta)


def _stage(host, upload, target, source, market_meta):
    return _stage_stream(host, upload.stream, upload.filename, target, source=source, market_meta=market_meta)


def _opk_path(host, relative, expected):
    """复查每一级目录，禁止将链接或新增的源码目录用于写入/删除。"""
    root = host.root / 'plugin/app'
    path = root / relative
    if not _directory(host.root, path.parent):
        raise ValueError(L10NAPI.t('The plugin file directory does not exist or contains a link'))
    parent = path.parent
    while True:
        if _stat(parent / 'app.json') is not None:
            raise ValueError(L10NAPI.t('Cannot write or delete files in a source plugin directory'))
        if parent == root:
            break
        parent = parent.parent
    info = _stat(path)
    if info is not None and (not stat.S_ISREG(info.st_mode) or resourceAPI.is_link(path)):
        raise ValueError(L10NAPI.t('The target must be a regular .opk file, not a directory or link'))
    if _stamp(info) != expected:
        raise ValueError(L10NAPI.t('Plugin files changed during this operation; refresh the directory and retry'))
    return path


def _file_sha256_and_size(path):
    digest = hashlib.sha256()
    total = 0
    with Path(path).open('rb') as stream:
        while True:
            chunk = stream.read(COPY_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            digest.update(chunk)
    return digest.hexdigest(), total


def _version_tuple(text):
    parts = re.findall(r'\d+|[A-Za-z]+', str(text or '').strip())
    result = []
    for part in parts:
        if part.isdigit():
            result.append((1, int(part)))
        else:
            result.append((0, part.lower()))
    return tuple(result) or ((1, 0),)


def _trim_trailing_zeros(nums):
    trimmed = list(nums)
    while len(trimmed) > 1 and trimmed[-1] == 0:
        trimmed.pop()
    return tuple(trimmed)


def _numeric_segments(text):
    return [int(part) for part in text.split('.')]


def _version_at_least(actual, minimum):
    try:
        from packaging.version import Version
        return Version(str(actual)) >= Version(str(minimum))
    except (ImportError, ValueError):
        try:
            return _version_tuple(actual) >= _version_tuple(minimum)
        except ValueError:
            return False


def _matches_pep440_specifier(installed_version, specifier):
    if not specifier or not specifier.strip():
        return True
    try:
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version
    except ImportError:
        # 未打包 packaging 时只支持纯数字版本；不能把无效约束当作版本 0。
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', installed_version):
            return False
    else:
        try:
            return Version(str(installed_version)) in SpecifierSet(specifier)
        except ValueError:
            return False
    try:
        return _matches_numeric_specifier(installed_version, specifier)
    except ValueError:
        return False


def _matches_numeric_specifier(installed_version, specifier):
    actual_nums = _numeric_segments(installed_version)
    actual_norm = _trim_trailing_zeros(actual_nums)
    for raw_clause in specifier.split(','):
        clause = raw_clause.strip()
        if not clause:
            continue
        match = SPECIFIER_CLAUSE_RE.fullmatch(clause)
        if match is None:
            return False
        op, target = match.group(1), match.group(2)
        wildcard = target.endswith('.*') and op in ('==', '!=')
        if wildcard:
            target = target[:-2]
        if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', target):
            return False
        target_nums = _numeric_segments(target)
        if wildcard:
            same_prefix = _trim_trailing_zeros(actual_nums[:len(target_nums)]) == _trim_trailing_zeros(target_nums)
            if (op == '==' and not same_prefix) or (op == '!=' and same_prefix):
                return False
            continue
        target_norm = _trim_trailing_zeros(target_nums)
        if op == '==' and actual_norm != target_norm:
            return False
        if op == '!=' and actual_norm == target_norm:
            return False
        if op == '>=' and actual_norm < target_norm:
            return False
        if op == '<=' and actual_norm > target_norm:
            return False
        if op == '>' and actual_norm <= target_norm:
            return False
        if op == '<' and actual_norm >= target_norm:
            return False
        if op == '~=':
            if len(target_nums) < 2 or actual_norm < target_norm:
                return False
            upper = target_nums[:-1]
            upper[-1] += 1
            if actual_norm >= _trim_trailing_zeros(upper):
                return False
    return True


def _find_python_module_spec(import_name, extra_lib_dir):
    if not isinstance(import_name, str) or not import_name.strip():
        return False
    parts = import_name.strip().split('.')
    if not all(part.isidentifier() for part in parts):
        return False
    # find_spec('pkg.child') 会导入并执行 pkg；静态检查只沿搜索路径逐层探测。
    try:
        spec = importlib.util.find_spec(parts[0])
        if spec is None and extra_lib_dir is not None:
            spec = importlib.machinery.PathFinder.find_spec(parts[0], [str(extra_lib_dir)])
        for segment in parts[1:]:
            if spec is None or not spec.submodule_search_locations:
                return False
            spec = importlib.machinery.PathFinder.find_spec(segment, spec.submodule_search_locations)
        return spec is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _find_python_package_version(package_name, extra_lib_dir):
    if not isinstance(package_name, str) or not package_name.strip():
        return None
    clean = package_name.strip()
    try:
        return metadata.version(clean)
    except metadata.PackageNotFoundError:
        pass
    if extra_lib_dir is not None and Path(extra_lib_dir).is_dir():
        folded = re.sub(r'[-_.]+', '-', clean).lower()
        for dist in metadata.distributions(path=[str(extra_lib_dir)]):
            dist_name = re.sub(r'[-_.]+', '-', str(dist.metadata.get('Name') or '')).lower()
            if dist_name == folded:
                return dist.version
    return None


def _run_market_item_static_checks(host, item):
    summary = item['summary']
    meta = summary.get('market_meta') if isinstance(summary.get('market_meta'), dict) else {}
    report = {
        'ok': True,
        'sha256_ok': True,
        'size_ok': True,
        'manifest_ok': not summary['validation_errors'],
        'compatibility_ok': item['validation_code'] != 'incompatible',
        'dependencies_ok': True,
        'python_ok': True,
        'actual_sha256': None,
        'actual_size': None,
        'missing_plugins': [],
        'outdated_plugins': [],
        'incompatible_plugins': [],
        'optional_plugin_warnings': [],
        'conflicts': [],
        'python_missing': [],
        'python_incompatible': [],
        'python_optional_warnings': [],
        'errors': list(summary['validation_errors']),
        'warnings': [],
    }
    try:
        staged_path = host.plugin_stage.source(item)
        actual_sha, actual_size = _file_sha256_and_size(staged_path)
    except (OSError, ValueError) as exc:
        report['sha256_ok'] = False
        report['size_ok'] = False
        report['errors'].append(str(exc))
        report['ok'] = False
        return report

    report['actual_sha256'] = actual_sha
    report['actual_size'] = actual_size
    expected_sha = meta.get('sha256')
    if not isinstance(expected_sha, str) or actual_sha != expected_sha:
        report['sha256_ok'] = False
        report['errors'].append(
            L10NAPI.t('Market OPK SHA-256 verification failed for {0}', summary.get('filename') or '')
        )

    expected_size = meta.get('size')
    if expected_size is not None and actual_size != expected_size:
        report['size_ok'] = False
        report['errors'].append(
            L10NAPI.t(
                'Market OPK size mismatch for {0}: expected {1}, got {2}',
                summary.get('filename') or '',
                expected_size,
                actual_size,
            )
        )

    manifest = item['manifest']

    meta_ns = meta.get('namespace')
    actual_ns = manifest.get('namespace')
    if meta_ns and actual_ns != meta_ns:
        report['manifest_ok'] = False
        report['errors'].append(
            L10NAPI.t(
                'OPK app.json namespace ({0}) does not match market metadata ({1})',
                actual_ns or '',
                meta_ns,
            )
        )
    expected_asset_name = f'{meta_ns or actual_ns}.opk' if (meta_ns or actual_ns) else ''
    if expected_asset_name:
        if summary.get('filename') != expected_asset_name or (
            meta.get('asset_name') and meta['asset_name'] != expected_asset_name
        ):
            report['manifest_ok'] = False
            report['errors'].append(
                L10NAPI.t('Market OPK asset filename must be {0}', expected_asset_name)
            )
    if 'version' in meta and meta['version'] is not None:
        app_version = manifest.get('version')
        if not isinstance(app_version, str) or app_version != meta['version']:
            report['manifest_ok'] = False
            report['errors'].append(
                L10NAPI.t(
                    'OPK app.json version ({0}) does not match market metadata ({1})',
                    str(app_version or ''),
                    meta['version'],
                )
            )
    if 'svn' in meta and meta['svn'] is not None:
        app_svn = manifest.get('svn')
        if type(app_svn) is not int or app_svn != meta['svn']:
            report['manifest_ok'] = False
            report['errors'].append(
                L10NAPI.t(
                    'OPK app.json svn ({0}) does not match market metadata ({1})',
                    str(app_svn if app_svn is not None else ''),
                    str(meta['svn']),
                )
            )

    min_olivos_svn = meta.get('min_olivos_svn')
    if type(min_olivos_svn) is int and min_olivos_svn > infoAPI.OlivOS_SVN:
        report['compatibility_ok'] = False
        report['errors'].append(
            L10NAPI.t(
                'Plugin {0} requires OlivOS SVN >= {1} (current SVN is {2})',
                meta_ns or actual_ns or summary.get('filename', ''),
                min_olivos_svn,
                infoAPI.OlivOS_SVN,
            )
        )
    max_olivos_svn = meta.get('max_olivos_svn')
    if type(max_olivos_svn) is int and infoAPI.OlivOS_SVN > max_olivos_svn:
        report['compatibility_ok'] = False
        report['errors'].append(
            L10NAPI.t(
                'Plugin {0} supports OlivOS SVN <= {1} (current SVN is {2})',
                meta_ns or actual_ns or summary.get('filename', ''),
                max_olivos_svn,
                infoAPI.OlivOS_SVN,
            )
        )

    deps = meta.get('dependencies') if isinstance(meta.get('dependencies'), dict) else {}
    lib_dir = host.root / 'lib/Lib'
    for py_dep in deps.get('python') or []:
        if not isinstance(py_dep, dict) or not isinstance(py_dep.get('package'), str):
            continue
        pkg = py_dep['package']
        raw_imp = py_dep.get('import_name')
        imp = raw_imp if isinstance(raw_imp, str) and raw_imp else pkg
        spec_str = py_dep.get('specifier') if isinstance(py_dep.get('specifier'), str) else ''
        optional = bool(py_dep.get('optional'))
        builtin_expected = bool(py_dep.get('builtin_expected'))
        found_spec = _find_python_module_spec(imp, lib_dir)
        if not found_spec:
            record = {'package': pkg, 'import_name': imp, 'specifier': spec_str, 'reason': py_dep.get('reason', '')}
            if optional:
                msg = L10NAPI.t('Optional Python dependency {0} is not installed', pkg)
                report['python_optional_warnings'].append(dict(record, message=msg))
                report['warnings'].append(msg)
            else:
                report['python_ok'] = False
                msg = L10NAPI.t('Required Python dependency {0} (import {1}) is missing', pkg, imp)
                report['python_missing'].append(record)
                report['errors'].append(msg)
            continue
        if spec_str.strip():
            installed_ver = _find_python_package_version(pkg, lib_dir)
            if installed_ver is None and imp != pkg:
                installed_ver = _find_python_package_version(imp.split('.', 1)[0], lib_dir)
            if installed_ver is None and builtin_expected:
                continue
            if installed_ver is None or not _matches_pep440_specifier(installed_ver, spec_str):
                record = {
                    'package': pkg,
                    'import_name': imp,
                    'specifier': spec_str,
                    'installed_version': installed_ver or 'unknown',
                    'reason': py_dep.get('reason', ''),
                }
                if optional:
                    msg = L10NAPI.t(
                        'Optional Python dependency {0} ({1}) does not satisfy {2}',
                        pkg,
                        installed_ver or 'unknown',
                        spec_str,
                    )
                    report['python_optional_warnings'].append(dict(record, message=msg))
                    report['warnings'].append(msg)
                else:
                    report['python_ok'] = False
                    msg = L10NAPI.t(
                        'Required Python dependency {0} ({1}) does not satisfy {2}',
                        pkg,
                        installed_ver or 'unknown',
                        spec_str,
                    )
                    report['python_incompatible'].append(record)
                    report['errors'].append(msg)

    report['ok'] = not report['errors']
    return report


def _run_market_dependency_graph_checks(report, item, projected):
    summary = item['summary']
    meta = summary.get('market_meta') if isinstance(summary.get('market_meta'), dict) else {}
    plugin_label = summary.get('namespace') or meta.get('namespace') or summary.get('filename', '')
    deps = meta.get('dependencies') if isinstance(meta.get('dependencies'), dict) else {}

    for dep in deps.get('plugins') or []:
        if not isinstance(dep, dict) or not isinstance(dep.get('namespace'), str):
            continue
        dep_ns = dep['namespace']
        min_svn = dep.get('min_svn')
        max_svn = dep.get('max_svn')
        min_ver = dep.get('min_version') if isinstance(dep.get('min_version'), str) else ''
        installed = projected.get(dep_ns)
        if installed is None:
            report['dependencies_ok'] = False
            report['missing_plugins'].append(dep)
            report['errors'].append(
                L10NAPI.t('Plugin {0} requires dependency plugin {1}', plugin_label, dep_ns)
            )
            continue
        inst_svn = installed['svn']
        inst_ver = installed['version']
        if type(min_svn) is int and inst_svn < min_svn:
            report['dependencies_ok'] = False
            report['outdated_plugins'].append(dict(dep, installed_svn=inst_svn, installed_version=inst_ver))
            report['errors'].append(
                L10NAPI.t(
                    'Plugin {0} requires {1} SVN >= {2} (current SVN is {3})',
                    plugin_label,
                    dep_ns,
                    min_svn,
                    inst_svn,
                )
            )
        elif min_ver and not _version_at_least(inst_ver, min_ver):
            report['dependencies_ok'] = False
            report['outdated_plugins'].append(dict(dep, installed_svn=inst_svn, installed_version=inst_ver))
            report['errors'].append(
                L10NAPI.t(
                    'Plugin {0} requires {1} version >= {2} (current version is {3})',
                    plugin_label,
                    dep_ns,
                    min_ver,
                    inst_ver,
                )
            )
        if type(max_svn) is int and inst_svn > max_svn:
            report['dependencies_ok'] = False
            report['incompatible_plugins'].append(dict(dep, installed_svn=inst_svn, installed_version=inst_ver))
            report['errors'].append(
                L10NAPI.t(
                    'Plugin {0} requires {1} SVN <= {2} (current SVN is {3})',
                    plugin_label,
                    dep_ns,
                    max_svn,
                    inst_svn,
                )
            )

    for dep in deps.get('optional_plugins') or []:
        if not isinstance(dep, dict) or not isinstance(dep.get('namespace'), str):
            continue
        dep_ns = dep['namespace']
        min_svn = dep.get('min_svn')
        max_svn = dep.get('max_svn')
        min_ver = dep.get('min_version') if isinstance(dep.get('min_version'), str) else ''
        installed = projected.get(dep_ns)
        if installed is None:
            msg = L10NAPI.t('Optional linked plugin {0} for {1} is not installed', dep_ns, plugin_label)
            report['optional_plugin_warnings'].append(dict(dep, status='missing', message=msg))
            report['warnings'].append(msg)
        elif ((type(min_svn) is int and installed['svn'] < min_svn)
              or (type(max_svn) is int and installed['svn'] > max_svn)
              or (min_ver and not _version_at_least(installed['version'], min_ver))):
            msg = L10NAPI.t(
                'Optional linked plugin {0} (SVN {1}) does not match the recommended version for {2}',
                dep_ns,
                installed['svn'],
                plugin_label,
            )
            report['optional_plugin_warnings'].append(
                dict(dep, status='version_mismatch', installed_svn=installed['svn'],
                     installed_version=installed['version'], message=msg)
            )
            report['warnings'].append(msg)

    for conf in deps.get('conflicts') or []:
        if not isinstance(conf, dict) or not isinstance(conf.get('namespace'), str):
            continue
        conf_ns = conf['namespace']
        if conf_ns in projected and conf_ns != plugin_label:
            report['dependencies_ok'] = False
            report['conflicts'].append(conf)
            reason = conf.get('reason') if isinstance(conf.get('reason'), str) and conf.get('reason') else ''
            if reason:
                report['errors'].append(
                    L10NAPI.t('Plugin {0} conflicts with {1}: {2}', plugin_label, conf_ns, reason)
                )
            else:
                report['errors'].append(
                    L10NAPI.t('Plugin {0} conflicts with {1}', plugin_label, conf_ns)
                )

    report['ok'] = not report['errors']


def _validate(host, body, files, stamps):
    plan = {key: [] for key in ('will_write', 'will_overwrite', 'will_delete', 'will_dedup_delete', 'warnings')}
    market_checks = {}
    result = {'ok': False, 'errors': [], 'item_errors': {}, 'plan': plan, 'market_checks': market_checks}
    writes, deletes, dedup = {}, {}, {}
    errors = result['errors']
    item_errors = result['item_errors']
    if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
        errors.append(L10NAPI.t('Read the plugin file list and revision first'))
        return result, writes, deletes, dedup
    if body['revision'] != files['revision']:
        message = L10NAPI.t('Disk plugin files changed; refresh the directory and review pending changes again')
        result.update(conflict=True, error=message)
        errors.append(message)
        return result, writes, deletes, dedup
    uploads, removals = body.get('uploads', []), body.get('deletes', [])
    if not isinstance(uploads, list) or not isinstance(removals, list):
        errors.append(L10NAPI.t('Upload and delete operations must be lists'))
        return result, writes, deletes, dedup
    if not uploads and not removals:
        errors.append(L10NAPI.t('At least one upload or delete operation is required'))
    active = host.plugin_stage.active()
    by_path = {item['path']: item for item in files['opks']}
    by_filename = {(item['parent_dir'], item['filename'].casefold()): item['path'] for item in by_path.values()}
    names = {}
    market_items = []

    for index, upload in enumerate(uploads, 1):
        if not isinstance(upload, dict) or not isinstance(upload.get('upload_id'), str):
            errors.append(L10NAPI.t('Upload item {0} is missing upload_id', index))
            continue
        upload_id = upload['upload_id']
        if upload_id not in active:
            item_errors[upload_id] = [L10NAPI.t('The upload staging does not exist or expired; upload again')]
            continue
        item = active[upload_id]
        summary = item['summary']
        is_market = summary.get('source') == 'market' or isinstance(summary.get('market_meta'), dict)
        static_report = None
        if is_market:
            static_report = _run_market_item_static_checks(host, item)
            market_checks[upload_id] = static_report
            market_items.append((upload_id, item, static_report))
        namespace = summary['namespace']
        if summary['validation_errors']:
            item_errors[upload_id] = list(static_report['errors'] if static_report else summary['validation_errors'])
            continue
        target = upload.get('target_dir', summary['target_dir'])
        failures, existing, options = _placement(files, namespace, target)
        key = namespace.casefold()
        if key in names:
            previous, old_name = names[key]
            message = (L10NAPI.t('The same batch cannot upload {0} twice', namespace)
                       if old_name == namespace else
                       L10NAPI.t('The same batch has a case-insensitive upload conflict: {0} / {1}',
                                 old_name, namespace))
            failures.append(message)
            if previous != upload_id:
                item_errors.setdefault(previous, []).append(message)
        else:
            names[key] = upload_id, namespace
        if summary['binary_warnings'] and upload.get('confirm_binaries') is not True:
            failures.append(L10NAPI.t('Confirm that plugins containing binaries or scripts may be installed'))
        final_dir = target
        if options:
            final_dir = upload.get('keep_dir')
            if final_dir not in options:
                failures.append(L10NAPI.t('Choose the final directory to keep; same-name OPKs elsewhere will be deleted'))  # noqa: E501
        if static_report and static_report['errors']:
            failures.extend(static_report['errors'])
        if failures:
            item_errors.setdefault(upload_id, []).extend(failures)
            continue
        filename = namespace + '.opk'
        destination = f'{final_dir}/{filename}' if final_dir else filename
        matching = {entry['path'] for entry in existing}
        other = destination if destination in by_path else by_filename.get((final_dir, filename.casefold()))
        try:
            # 在不区分后缀大小写的文件系统上，显式识别同一个文件，而不是写入后将其再删除。
            actual = _stamp(_stat(host.root / 'plugin/app' / destination))
            if actual is not None and other not in matching:
                raise ValueError(L10NAPI.t(
                    'The target file is occupied by another plugin, directory, or link: {0}',
                    other or destination))
            same_file = other if other and actual == stamps[other] else destination
            pending_dedup = matching - {same_file}
            host.plugin_stage.source(item)
            _opk_path(host, same_file, stamps.get(same_file))
            for path in pending_dedup:
                _opk_path(host, path, stamps[path])
        except (OSError, ValueError) as error:
            item_errors[upload_id] = [str(error)]
            continue
        writes[same_file] = item
        plan['will_overwrite' if same_file in stamps else 'will_write'].append(same_file)
        plan['warnings'].extend(f'{summary["filename"]}：{warning}' for warning in summary['warnings'])
        plan['warnings'].extend(L10NAPI.t(
            '{0} contains sensitive files: {1}', summary['filename'], name)
            for name in summary['binary_warnings'])
        for path in pending_dedup:
            dedup[path] = upload_id
    for path in removals:
        if not isinstance(path, str):
            errors.append(L10NAPI.t('Delete targets must be .opk paths relative to plugin/app'))
            continue
        if path not in by_path:
            item_errors[path] = [L10NAPI.t('Only existing .opk files may be deleted; source plugins, directories and links are not allowed')]  # noqa: E501
            continue
        try:
            _opk_path(host, path, stamps[path])
        except (OSError, ValueError) as error:
            item_errors[path] = [str(error)]
            continue
        if path not in writes and path not in dedup:
            deletes[path] = None

    if market_items:
        projected = {}
        excluded_opks = set(deletes) | set(dedup) | set(writes)

        def consider(plugin):
            if plugin.get('parse_error') or not plugin.get('namespace'):
                return
            ns = plugin['namespace']
            svn = plugin['svn'] if type(plugin.get('svn')) is int else 0
            # 重复副本按加载器实际选中的路径判断；未加载时才按 SVN 估算。
            previous = projected.get(ns)
            if previous is None or (plugin.get('loaded', False), svn) > (previous['loaded'], previous['svn']):
                projected[ns] = {'version': str(plugin.get('version', '0')), 'svn': svn,
                                 'loaded': plugin.get('loaded', False)}

        for plugin in files['source_plugins']:
            consider(plugin)
        for plugin in files['opks']:
            if plugin['path'] not in excluded_opks:
                consider(plugin)
        for pending in writes.values():
            consider(pending['summary'])

        failed_market_ids = set()
        for upload_id, item, report in market_items:
            prior_err_count = len(report['errors'])
            _run_market_dependency_graph_checks(report, item, projected)
            new_graph_errors = report['errors'][prior_err_count:]
            if new_graph_errors:
                existing_errs = item_errors.setdefault(upload_id, [])
                for err in new_graph_errors:
                    if err not in existing_errs:
                        existing_errs.append(err)
            if report['warnings']:
                for warn in report['warnings']:
                    formatted = f'{item["summary"]["filename"]}：{warn}'
                    if formatted not in plan['warnings']:
                        plan['warnings'].append(formatted)
            if not report['ok']:
                failed_market_ids.add(upload_id)

        if failed_market_ids:
            removed_write_paths = [p for p, w_item in writes.items() if w_item['upload_id'] in failed_market_ids]
            for path in removed_write_paths:
                writes.pop(path, None)
                if path in plan['will_write']:
                    plan['will_write'].remove(path)
                if path in plan['will_overwrite']:
                    plan['will_overwrite'].remove(path)
            for path in [p for p, uid in dedup.items() if uid in failed_market_ids]:
                dedup.pop(path, None)

    plan['will_delete'] = list(deletes)
    plan['will_dedup_delete'] = sorted(dedup)
    for path in writes.keys() & dedup.keys():
        item_errors.setdefault(writes[path]['upload_id'], []).append(L10NAPI.t('Other upload operations will also delete this file: {0}', path))  # noqa: E501
    result['ok'] = not errors and not item_errors
    if not result['ok']:
        result.setdefault('error', errors[0] if errors else L10NAPI.t('Pending changes contain errors'))
    return result, writes, deletes, dedup


def _commit(host, writes, deletes, dedup, files, stamps):
    applied = []
    installed = set()
    for relative, item in writes.items():
        upload_id = item['upload_id']
        namespace = item['summary']['namespace']
        entry = {'action': 'write', 'path': relative, 'ok': False, 'upload_id': upload_id}
        try:
            source = host.plugin_stage.source(item)
            destination = _opk_path(host, relative, stamps.get(relative))
            opkAPI.rebuild_opk_file(source, destination)
            host.log(2, L10NAPI.t('WebUI installed OPK [{0}]: {1}', namespace, relative))
            entry['ok'] = True
            installed.add(upload_id)
        except (OSError, ValueError) as error:
            entry['error'] = str(error)
        applied.append(entry)
    namespaces = {item['path']: item['namespace'] for item in files['opks']}
    for relative in sorted(set(dedup) | deletes.keys()):
        entry = {'action': 'delete', 'path': relative, 'ok': False}
        if relative in dedup and dedup[relative] not in installed:
            entry['error'] = L10NAPI.t('Failed to write the new OPK; the original copy was preserved')
        else:
            try:
                _opk_path(host, relative, stamps[relative]).unlink()
                host.log(2, L10NAPI.t('WebUI deleted OPK [{0}]: {1}', namespaces[relative], relative))
                entry['ok'] = True
            except (OSError, ValueError) as error:
                entry['error'] = str(error)
        applied.append(entry)
    if any(entry['ok'] for entry in applied):
        with host.lock:
            host.plugin_files_changed_at = time.time()
    for upload_id in installed:
        try:
            host.plugin_stage.discard(upload_id)
        except OSError as error:
            host.log(3, L10NAPI.t('Unable to clean the submitted OPK staging [{0}]: {1}', upload_id, error.strerror))
            host.plugin_stage.items[upload_id]['deadline'] = 0  # 后续维护再次清理，不能再次提交。
    try:
        snapshot, _ = _scan(host)
    except OSError:
        return {'ok': False, 'error': L10NAPI.t('The operation completed but the latest directory snapshot could not be read; refresh the directory'), 'applied': applied,  # noqa: E501
                'revision': None, 'reload_required': bool(host.plugin_files_changed_at)}
    return {'ok': all(item['ok'] for item in applied), 'applied': applied, 'revision': snapshot['revision'],
            'reload_required': snapshot['reload_required']}


def register_routes(host):
    app = host.app

    def check_auth_revision():
        with host.lock:
            if host.credentials is None or g.webui_auth_revision != host.credentials['revision']:
                abort(401)

    @app.get('/api/plugins/files')
    def plugin_files():
        with host.plugin_fs_lock:
            files, _ = _scan(host)
            files['staged'] = [_stage_summary(item, files) for item in host.plugin_stage.active().values()]
            return jsonify(files)

    @app.post(STAGE_URL)
    def stage():
        upload = request.files.get('file')
        if upload is None or not upload.filename or not upload.filename.lower().endswith('.opk'):
            return jsonify(error=L10NAPI.t('Only .opk files are supported; .zip is not accepted')), 400
        if not _safe_name(upload.filename):
            return jsonify(error=L10NAPI.t('The uploaded .opk filename is invalid; rename it first')), 400
        source = request.form.get('source', 'manual')
        if source not in ('manual', 'market'):
            return jsonify(error=L10NAPI.t('Invalid upload source')), 400
        market_meta = None
        raw_market_meta = request.form.get('market_meta')
        if raw_market_meta is not None and raw_market_meta.strip():
            try:
                market_meta = json.loads(raw_market_meta)
            except (ValueError, RecursionError):
                return jsonify(error=L10NAPI.t('market_meta must be a valid JSON object')), 400
            if not isinstance(market_meta, dict):
                return jsonify(error=L10NAPI.t('market_meta must be a valid JSON object')), 400
        try:
            market_meta = validate_market_meta(market_meta, require_market=(source == 'market'))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        with host.plugin_fs_lock:
            check_auth_revision()
            host.plugin_stage.expire()
            return jsonify(_stage(host, upload, request.form.get('target_dir', ''), source, market_meta))

    @app.delete(STAGE_URL + '/<upload_id>')
    def discard_stage(upload_id):
        with host.plugin_fs_lock:
            check_auth_revision()
            if not host.plugin_stage.discard(upload_id):
                return jsonify(error=L10NAPI.t('The upload staging does not exist or expired')), 404
            return jsonify(ok=True)

    @app.delete(STAGE_URL)
    def clear_stage():
        with host.plugin_fs_lock:
            check_auth_revision()
            host.plugin_stage.clear(strict=True)
            return jsonify(ok=True)

    @app.post('/api/plugins/batch/validate')
    @app.post('/api/plugins/batch/commit')
    def batch():
        body = request.get_json()
        with host.plugin_fs_lock:
            check_auth_revision()
            files, stamps = _scan(host)
            result, writes, deletes, dedup = _validate(host, body, files, stamps)
            if result.get('conflict'):
                return jsonify(result), 409
            if request.path == '/api/plugins/batch/validate':
                return jsonify(result)
            if not result['ok']:
                return jsonify(result), 400
            return jsonify(_commit(host, writes, deletes, dedup, files, stamps))
