# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tools/release/sync_update_source.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   校验并同步 OlivOS 更新源构建产物到 COS
'''

import argparse
import json
import os
import re
import stat
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

import requests

ROOT = Path(__file__).resolve().parents[2]

GITHUB_REPO = 'OlivOS-Team/OlivOS'
GITHUB_API = 'https://api.github.com/repos/' + GITHUB_REPO
GITHUB_RELEASE = 'https://github.com/' + GITHUB_REPO + '/releases/download/'
GITHUB_CONTENTS = GITHUB_API + '/contents/'

COS_BUCKET = 'olivos-update-1253866028'
COS_REGION = 'ap-shanghai'
DEFAULT_PUBLIC_BASE = 'https://olivos-update-1253866028.cos.ap-shanghai.myqcloud.com'

PLATFORM_KEYS = (
    'windows-x64-gui',
    'windows-x64-cli',
    'windows-arm64-gui',
    'windows-arm64-cli',
    'linux-x64-cli',
    'linux-arm64-cli',
    'macos-x64-cli',
    'macos-arm64-cli',
)
WINDOWS_KEYS = frozenset(PLATFORM_KEYS[:4])
WINDOWS_EXECUTABLES = ('OlivOS.exe', 'OlivOS_debug.exe')
UNIX_EXECUTABLES = ('OlivOS', 'OlivOS.bin')

MAX_DOWNLOAD = 512 * 1024 * 1024
MAX_ENTRY = 512 * 1024 * 1024
TIMEOUT = (15, 120)
RETRIES = 3
COS_TIMEOUT = 60
UPLOAD_PART_SIZE = 5
UPLOAD_THREADS = 10
PROBE_SIZE = 2 * 1024 * 1024
PROBE_PART_SIZE = 1
PROBE_THREADS = 2
MIN_UPLOAD_WAIT = 30 * 60
MAX_UPLOAD_WAIT = int(5.5 * 60 * 60)
UPLOAD_ATTEMPTS = 20
UPLOAD_RETRY_DELAY = 5

VERSION_RE = re.compile(r"^OlivOS_Version\s*=\s*'([^']+)'", re.MULTILINE)
SVN_RE = re.compile(r'^OlivOS_SVN\s*=\s*(\d+)', re.MULTILINE)

SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'OlivOS-update-source-sync/1.0'
if os.environ.get('GITHUB_TOKEN'):
    SESSION.headers['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']


class SyncError(RuntimeError):
    '''同步失败，CI 退出码 1。'''


class SkipSync(SyncError):
    '''版本/渠道不匹配，跳过上传，CI 退出码 0。'''


def log(message):
    print(message, flush=True)


def api_json(url):
    last_error = None
    for attempt in range(RETRIES):
        try:
            response = SESSION.get(url, timeout=TIMEOUT)
            if response.status_code == 404:
                raise SyncError('GitHub API 资源不存在: ' + url)
            response.raise_for_status()
            return response.json()
        except SyncError:
            raise
        except (requests.RequestException, ValueError) as error:
            last_error = error
            if attempt + 1 == RETRIES:
                break
            time.sleep(1 + attempt)
    raise SyncError('GitHub API 请求失败: %s (%s)' % (url, last_error)) from None


def resolve_release(tag, require_published=False):
    if tag == 'latest':
        url = GITHUB_API + '/releases/latest'
    else:
        url = GITHUB_API + '/releases/tags/' + quote(tag, safe='')
    payload = api_json(url)
    if not isinstance(payload, dict):
        raise SyncError('GitHub API 返回了无效 release')
    tag_name = payload.get('tag_name')
    if not isinstance(tag_name, str) or not tag_name:
        raise SyncError('GitHub release 缺少 tag_name')
    if require_published and payload.get('draft'):
        raise SyncError('GitHub release 仍是 draft: ' + tag_name)
    assets = {
        item.get('name')
        for item in payload.get('assets', [])
        if isinstance(item, dict) and isinstance(item.get('name'), str)
    }
    return tag_name, bool(payload.get('prerelease')), assets


def read_code_version():
    path = ROOT / 'OlivOS/core/info/infoAPI.py'
    try:
        text = path.read_text(encoding='utf-8')
    except OSError as error:
        raise SyncError('无法读取 infoAPI.py: %s' % error) from None
    version_match = VERSION_RE.search(text)
    svn_match = SVN_RE.search(text)
    if version_match is None or svn_match is None:
        raise SyncError('无法从 infoAPI.py 读取 OlivOS_Version/OlivOS_SVN')
    return version_match.group(1), int(svn_match.group(1))


def validate_url(label, value, asset):
    if not isinstance(value, str):
        raise SyncError('%s 必须是字符串' % label)
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise SyncError('%s 必须是 https 且不能包含凭据' % label)
    if PurePosixPath(parsed.path).name != asset:
        raise SyncError('%s 的 basename 必须等于 asset (%s)' % (label, asset))


def parse_manifest(data):
    if not isinstance(data, dict):
        raise SyncError('manifest 顶层必须是对象')
    if data.get('schema') != 2:
        raise SyncError('manifest schema 必须为 2')
    channel = data.get('channel')
    if channel not in ('latest', 'beta'):
        raise SyncError('manifest channel 必须是 latest 或 beta')
    tag = data.get('tag')
    version = data.get('version')
    svn = data.get('svn')
    if (not isinstance(tag, str) or not tag or len(tag) > 255 or any(c.isspace() or not c.isprintable() for c in tag)
            or re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-ci', tag)):
        raise SyncError('manifest tag 无效或为 CI 保留标识')
    if (not isinstance(version, str) or len(version) > 61
            or not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version)):
        raise SyncError('manifest version 必须为数值形式的主.次.补丁版本')
    if type(svn) is not int or svn <= 0:
        raise SyncError('manifest svn 必须是正整数')
    platforms = data.get('platforms')
    if not isinstance(platforms, dict):
        raise SyncError('manifest platforms 必须是对象')
    if set(platforms) != set(PLATFORM_KEYS):
        missing = sorted(set(PLATFORM_KEYS) - set(platforms))
        unknown = sorted(set(platforms) - set(PLATFORM_KEYS))
        details = []
        if missing:
            details.append('缺少: ' + ', '.join(missing))
        if unknown:
            details.append('未知: ' + ', '.join(unknown))
        raise SyncError('platforms 平台键不完整（%s）' % '；'.join(details))
    for key in PLATFORM_KEYS:
        item = platforms[key]
        if not isinstance(item, dict):
            raise SyncError('%s 必须是对象' % key)
        asset = item.get('asset')
        if (not isinstance(asset, str) or not asset or asset in ('.', '..')
                or PurePosixPath(asset).name != asset):
            raise SyncError('%s.asset 必须是文件名' % key)
        validate_url(key + '.url', item.get('url'), asset)
        mirrors = item.get('mirrors')
        if not isinstance(mirrors, list) or not mirrors:
            raise SyncError('%s.mirrors 必须是非空数组' % key)
        for index, mirror in enumerate(mirrors):
            validate_url('%s.mirrors[%d]' % (key, index), mirror, asset)
    return data


def load_manifest(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError) as error:
        raise SyncError('无法读取 manifest %s: %s' % (path, error)) from None
    return parse_manifest(data)


def load_main_manifest(channel):
    url = GITHUB_CONTENTS + channel + '.json?ref=main'
    last_error = None
    for attempt in range(RETRIES):
        try:
            response = SESSION.get(url, timeout=TIMEOUT, headers={
                'Accept': 'application/vnd.github.raw',
                'Cache-Control': 'no-cache',
            })
            if response.status_code == 404:
                raise SyncError('manifest 不存在: ' + url)
            response.raise_for_status()
            return parse_manifest(response.json())
        except SyncError:
            raise
        except (requests.RequestException, ValueError) as error:
            last_error = error
            if attempt + 1 == RETRIES:
                break
            time.sleep(1 + attempt)
    raise SyncError('manifest 请求失败: %s (%s)' % (url, last_error)) from None


def load_manifest_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise SyncError('manifest URL 必须是 https 且不能包含凭据')
    last_error = None
    for attempt in range(RETRIES):
        try:
            response = requests.get(url, timeout=TIMEOUT, headers={
                'User-Agent': SESSION.headers.get('User-Agent', 'OlivOS-update-source-sync/1.0'),
                'Cache-Control': 'no-cache',
            })
            if response.status_code == 404:
                raise SyncError('manifest 不存在: ' + url)
            response.raise_for_status()
            if urlsplit(response.url).scheme != 'https':
                raise SyncError('manifest 发生了非 https 跳转: ' + response.url)
            return parse_manifest(response.json())
        except SyncError:
            raise
        except (requests.RequestException, ValueError) as error:
            last_error = error
            if attempt + 1 == RETRIES:
                break
            time.sleep(1 + attempt)
    raise SyncError('manifest 请求失败: %s (%s)' % (url, last_error)) from None


def load_follow_manifest(args):
    if args.manifest_url:
        return load_manifest_url(args.manifest_url), args.manifest_url
    if args.manifest:
        path = Path(args.manifest)
        return load_manifest(path), str(path)
    url = GITHUB_CONTENTS + args.channel + '.json?ref=main'
    return load_main_manifest(args.channel), url


def load_state(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(path, manifest, release_tag):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        'channel': manifest['channel'],
        'tag': release_tag,
        'version': manifest['version'],
        'svn': manifest['svn'],
        'synced_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    }
    temporary = path.with_name('.' + path.name + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def check_release(manifest, release_tag, prerelease, release_assets, code_version, code_svn):
    channel = manifest['channel']
    tag = manifest['tag']
    version = manifest['version']
    svn = manifest['svn']
    if tag != release_tag:
        raise SkipSync('manifest tag %s 与 release tag %s 不一致' % (tag, release_tag))
    if version != code_version:
        raise SkipSync('manifest version %s 与代码 %s 不一致' % (version, code_version))
    if svn != code_svn:
        raise SkipSync('manifest svn %s 与代码 %s 不一致' % (svn, code_svn))
    if channel == 'latest' and prerelease:
        raise SkipSync('预发布 release 不能使用 latest manifest')
    if channel == 'beta' and not prerelease:
        raise SkipSync('正式 release 不能使用 beta manifest')
    missing = sorted({item['asset'] for item in manifest['platforms'].values()} - release_assets)
    if missing:
        raise SyncError('release 缺少资产: ' + ', '.join(missing))


def check_follow_release(manifest, release_tag, release_assets):
    '''follow 模式：只确认 release 与 manifest tag 一致、资产齐全，不校验代码版本。'''
    if release_tag != manifest['tag']:
        raise SyncError('GitHub release tag %s 与 manifest tag %s 不一致' % (
            release_tag, manifest['tag']))
    missing = sorted({item['asset'] for item in manifest['platforms'].values()} - release_assets)
    if missing:
        raise SyncError('release 缺少资产: ' + ', '.join(missing))


def check_publish_addresses(manifest, publisher):
    '''确认每个平台都保留 COS 发布目标地址，允许它位于 url 或 mirrors 中。'''
    for key in PLATFORM_KEYS:
        item = manifest['platforms'][key]
        expected = publisher.public_url(item['asset'])
        if expected not in [item['url']] + item['mirrors']:
            raise SyncError('%s 缺少发布目标地址: %s' % (key, expected))


def expected_executables(key):
    return WINDOWS_EXECUTABLES if key in WINDOWS_KEYS else UNIX_EXECUTABLES


def validate_zip(path, key):
    expected = expected_executables(key)
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad is not None:
                raise SyncError('%s 的 zip 校验失败: %s' % (path.name, bad))
            members = [
                item for item in archive.infolist()
                if str(PurePosixPath(item.filename)) in expected
            ]
            if len(members) != 1 or members[0].is_dir():
                raise SyncError('%s 内必须恰好包含一个 %s' % (path.name, '/'.join(expected)))
            member = members[0]
            if member.file_size > MAX_ENTRY:
                raise SyncError('%s 内可执行文件超过 %d 字节' % (path.name, MAX_ENTRY))
            if stat.S_ISLNK(member.external_attr >> 16):
                raise SyncError('%s 内可执行文件不能是符号链接' % path.name)
    except SyncError:
        raise
    except zipfile.BadZipFile:
        raise SyncError('%s 不是有效的 zip' % path.name) from None
    except RuntimeError as error:
        raise SyncError('%s 无法读取: %s' % (path.name, error)) from None


def download(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name('.%s.%d.part' % (destination.name, os.getpid()))
    try:
        for attempt in range(RETRIES):
            try:
                with SESSION.get(url, stream=True, timeout=TIMEOUT) as response:
                    if response.status_code == 404:
                        raise SyncError('资源不存在: ' + url)
                    response.raise_for_status()
                    if urlsplit(response.url).scheme != 'https':
                        raise SyncError('下载发生了非 https 跳转: ' + response.url)
                    total = 0
                    with temporary.open('wb') as stream:
                        for chunk in response.iter_content(1024 * 1024):
                            if not chunk:
                                continue
                            total += len(chunk)
                            if total > MAX_DOWNLOAD:
                                raise SyncError('下载超过 %d 字节: %s' % (MAX_DOWNLOAD, url))
                            stream.write(chunk)
                        stream.flush()
                        os.fsync(stream.fileno())
                os.replace(temporary, destination)
                return
            except SyncError:
                raise
            except (requests.RequestException, OSError) as error:
                if attempt + 1 == RETRIES:
                    raise SyncError('下载失败: %s (%s)' % (url, error)) from None
                time.sleep(1 + attempt)
    finally:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass


def release_asset_url(tag, asset):
    return GITHUB_RELEASE + quote(tag, safe='') + '/' + quote(asset, safe='')


class UploadBudget(object):
    '''按探测速率和实际进度动态计算上传等待预算。'''

    def __init__(self, total_bytes, probe_rate):
        now = time.monotonic()
        estimated = max(total_bytes, 1) / max(probe_rate, 1.0)
        wait = min(MAX_UPLOAD_WAIT, max(MIN_UPLOAD_WAIT, estimated * 2))
        self.start = now
        self.total_bytes = max(total_bytes, 1)
        self.deadline = now + wait
        self.max_deadline = now + MAX_UPLOAD_WAIT

    def extend(self, done):
        if done <= 0:
            return
        elapsed = max(time.monotonic() - self.start, 0.001)
        rate = done / elapsed
        remaining = max(self.total_bytes - done, 0)
        candidate = time.monotonic() + (remaining / max(rate, 1.0)) * 2
        self.deadline = min(self.max_deadline, max(self.deadline, candidate))

    def expired(self):
        return time.monotonic() >= self.deadline

    def minutes_left(self):
        return max(0.0, self.deadline - time.monotonic()) / 60.0


class Publisher(object):
    def put(self, name, path):
        raise NotImplementedError

    def public_url(self, name):
        raise NotImplementedError


class CosPublisher(Publisher):
    def __init__(self, channel):
        secret_id = os.environ.get('COS_SECRET_ID', '').strip()
        secret_key = os.environ.get('COS_SECRET_KEY', '').strip()
        if not secret_id or not secret_key:
            raise SyncError('未设置 COS_SECRET_ID/COS_SECRET_KEY')
        try:
            from qcloud_cos import CosConfig, CosS3Client
        except ImportError:
            raise SyncError('缺少 qcloud_cos，请安装 cos-python-sdk-v5') from None
        self.channel = channel
        self.prefix = channel
        self.base_url = os.environ.get('OLIVOS_PUBLISH_PUBLIC_BASE', DEFAULT_PUBLIC_BASE).strip().rstrip('/')
        parsed = urlsplit(self.base_url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise SyncError('OLIVOS_PUBLISH_PUBLIC_BASE 必须是 https 且不能包含凭据')
        config = CosConfig(
            Region=COS_REGION,
            SecretId=secret_id,
            SecretKey=secret_key,
            Timeout=COS_TIMEOUT,
            **({'Domain': os.environ['OLIVOS_COS_DOMAIN'].strip()}
               if os.environ.get('OLIVOS_COS_DOMAIN', '').strip() else {})
        )
        self.client = CosS3Client(config)

    def probe(self):
        '''上传 2MB 分片探测对象，测量上传速率并清理；固定文件名覆盖上一次探测。'''
        key = self.prefix + '/.probe'
        probe_path = None
        try:
            with tempfile.NamedTemporaryFile(prefix='olivos-cos-probe-', delete=False) as stream:
                stream.write(b'\0' * PROBE_SIZE)
                probe_path = Path(stream.name)
            started = time.monotonic()
            self.client.upload_file(
                Bucket=COS_BUCKET,
                Key=key,
                LocalFilePath=str(probe_path),
                PartSize=PROBE_PART_SIZE,
                MAXThread=PROBE_THREADS,
                EnableMD5=True,
                ContentType='application/octet-stream',
                CacheControl='no-store',
            )
            elapsed = max(time.monotonic() - started, 0.001)
        finally:
            if probe_path is not None:
                try:
                    probe_path.unlink()
                except OSError:
                    pass
            try:
                self.client.delete_object(Bucket=COS_BUCKET, Key=key)
            except Exception as error:
                log('probe cleanup failed: %s' % error)
        rate = PROBE_SIZE / elapsed
        log('upload probe: %.2f MB/s (%d bytes in %.1fs)' % (
            rate / 1024 / 1024, PROBE_SIZE, elapsed))
        return max(rate, 1.0)

    def put(self, name, path, budget=None, uploaded_before=0):
        key = self.prefix + '/' + name
        log('upload %s ...' % name)
        milestone = [0]

        def progress(done, total):
            if budget is not None:
                budget.extend(uploaded_before + done)
            percent = int(done * 100 / total) if total else 100
            for point in (25, 50, 75, 100):
                if percent >= point > milestone[0]:
                    milestone[0] = point
                    log('  %s %d%%' % (name, point))

        response = self.client.upload_file(
            Bucket=COS_BUCKET,
            Key=key,
            LocalFilePath=str(path),
            PartSize=UPLOAD_PART_SIZE,
            MAXThread=UPLOAD_THREADS,
            EnableMD5=True,
            StorageClass='STANDARD',
            ContentType='application/zip',
            CacheControl='no-cache',
            progress_callback=progress,
        )
        log('upload %s done (%s)' % (name, response.get('ETag', '')))

    def public_url(self, name):
        return self.base_url + '/' + self.prefix + '/' + name


def set_output(name, value):
    path = os.environ.get('GITHUB_OUTPUT')
    if not path:
        return
    with open(path, 'a', encoding='utf-8') as stream:
        stream.write('%s=%s\n' % (name, value))


def write_summary(lines):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if not path:
        return
    with open(path, 'a', encoding='utf-8') as stream:
        stream.write('\n'.join(lines) + '\n')


def run(args):
    if args.follow_manifest:
        manifest, manifest_source = load_follow_manifest(args)
        if manifest['channel'] != args.channel:
            raise SyncError('manifest channel %s 与 --channel %s 不一致' % (manifest['channel'], args.channel))
        log('manifest: %s' % manifest_source)
        log('follow-manifest: 使用 manifest tag %s' % manifest['tag'])
        if args.tag != 'latest':
            log('follow-manifest: 忽略 --tag %s' % args.tag)

        if args.state and not args.force and not args.dry_run:
            state = load_state(args.state)
            if state.get('tag') == manifest['tag'] and state.get('channel') == args.channel:
                log('state: %s 已同步，跳过' % manifest['tag'])
                log('result=skipped')
                set_output('result', 'skipped')
                set_output('tag', manifest['tag'])
                write_summary([
                    '## Update source skipped',
                    '',
                    '- release: `%s`' % manifest['tag'],
                    '- channel: `%s`' % args.channel,
                    '- reason: state 中已有同 tag 记录',
                    '- result: skipped',
                ])
                return 0

        release_tag, prerelease, release_assets = resolve_release(
            manifest['tag'], require_published=True)
        check_follow_release(manifest, release_tag, release_assets)
        log('release: %s (%s)' % (release_tag, 'prerelease' if prerelease else 'stable'))
    else:
        code_version, code_svn = read_code_version()
        manifest_path = Path(args.manifest) if args.manifest else ROOT / (args.channel + '.json')
        manifest = load_manifest(manifest_path)
        if manifest['channel'] != args.channel:
            raise SyncError('manifest channel %s 与 --channel %s 不一致' % (manifest['channel'], args.channel))
        release_tag, prerelease, release_assets = resolve_release(args.tag)
        check_release(manifest, release_tag, prerelease, release_assets, code_version, code_svn)
        log('release: %s (%s)' % (release_tag, 'prerelease' if prerelease else 'stable'))
        log('manifest: %s' % manifest_path)

    publisher = None
    probe_rate = None
    if not args.dry_run:
        publisher = CosPublisher(args.channel)
        check_publish_addresses(manifest, publisher)
        probe_rate = publisher.probe()

    with tempfile.TemporaryDirectory(prefix='olivos-update-sync-') as temporary:
        temporary = Path(temporary)
        downloaded = []
        for key in PLATFORM_KEYS:
            item = manifest['platforms'][key]
            asset = item['asset']
            path = temporary / asset
            log('download %s (%s) ...' % (asset, key))
            download(release_asset_url(release_tag, asset), path)
            validate_zip(path, key)
            log('download %s done' % asset)
            downloaded.append((key, asset, path))

        if args.dry_run:
            log('dry-run: 已下载并通过校验: %s' % ', '.join(asset for _, asset, _ in downloaded))
            log('result=success')
            set_output('result', 'success')
            set_output('dry_run', 'true')
            write_summary([
                '## Update source dry-run',
                '',
                '- release: `%s`' % release_tag,
                '- channel: `%s`' % args.channel,
                '- result: success (dry-run)',
            ])
            return 0

        total_bytes = sum(path.stat().st_size for _, _, path in downloaded)
        budget = UploadBudget(total_bytes, probe_rate)
        log('upload budget: %.1f min (probe %.2f MB/s, total %.1f MB)' % (
            budget.minutes_left(), probe_rate / 1024 / 1024, total_bytes / 1024 / 1024))
        uploaded_before = 0
        for key, asset, path in downloaded:
            attempts = 0
            while True:
                attempts += 1
                try:
                    publisher.put(asset, path, budget, uploaded_before)
                    break
                except Exception as error:
                    if attempts >= UPLOAD_ATTEMPTS or budget.expired():
                        raise
                    delay = min(60, UPLOAD_RETRY_DELAY * attempts)
                    log('upload %s retry %d/%d after %ds: %s: %s' % (
                        asset, attempts, UPLOAD_ATTEMPTS, delay, type(error).__name__, error))
                    time.sleep(delay)
            uploaded_before += path.stat().st_size
            log('synced %s (%s)' % (asset, key))

    if args.follow_manifest and args.state:
        try:
            write_state(args.state, manifest, release_tag)
        except OSError as error:
            log('state write failed: %s' % error)

    log('result=success')
    set_output('result', 'success')
    set_output('tag', release_tag)
    write_summary([
        '## Update source synced',
        '',
        '- release: `%s`' % release_tag,
        '- channel: `%s`' % args.channel,
        '- assets: %d' % len(PLATFORM_KEYS),
        '- result: success',
    ])
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='校验并同步 OlivOS 更新源构建产物到 COS')
    parser.add_argument('--channel', required=True, choices=('latest', 'beta'), help='发布渠道')
    parser.add_argument('--tag', default='latest', help='release tag；默认 latest；--follow-manifest 时忽略')
    parser.add_argument('--manifest', help='manifest 路径；默认仓库根目录 <channel>.json')
    parser.add_argument('--follow-manifest', action='store_true',
                        help='按 GitHub main 的 <channel>.json 同步，使用 manifest 中的 tag，不校验代码版本')
    parser.add_argument('--manifest-url', help='follow 模式的 manifest URL；默认 GitHub main 的 <channel>.json')
    parser.add_argument('--state', help='follow 模式的状态文件；相同 tag 跳过上传')
    parser.add_argument('--force', action='store_true', help='忽略 state，强制重新上传')
    parser.add_argument('--dry-run', action='store_true', help='只下载/校验，不写 COS')
    parser.add_argument('--debug', action='store_true', help='失败时显示异常堆栈')
    args = parser.parse_args(argv)
    if not args.follow_manifest and (args.manifest_url or args.state or args.force):
        parser.error('--manifest-url/--state/--force 只能与 --follow-manifest 一起使用')
    try:
        return run(args)
    except SkipSync as error:
        reason = str(error)
        log('result=skipped')
        log('skip reason: ' + reason)
        set_output('result', 'skipped')
        set_output('reason', reason)
        write_summary([
            '## Update source skipped',
            '',
            '- reason: %s' % reason,
            '- result: skipped',
        ])
        return 0
    except SyncError as error:
        print('同步失败: ' + str(error), file=sys.stderr)
        set_output('result', 'failed')
        set_output('reason', str(error))
        write_summary([
            '## Update source failed',
            '',
            '- reason: %s' % str(error),
            '- result: failed',
        ])
        if args.debug:
            raise
        return 1
    except Exception as error:
        print('同步失败: %s: %s' % (type(error).__name__, error), file=sys.stderr)
        set_output('result', 'failed')
        set_output('reason', '%s: %s' % (type(error).__name__, error))
        if args.debug:
            raise
        return 1


if __name__ == '__main__':
    sys.exit(main())
