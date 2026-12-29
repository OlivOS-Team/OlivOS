# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/updateAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import os
import platform
import re
import secrets
import socket
import stat
import tempfile
import threading
from collections import namedtuple
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path, PurePosixPath
from urllib.parse import urljoin, urlsplit

import olivos_booter
import time
import requests as req
import json
import shutil
import zipfile
import zlib
import hashlib

import OlivOS
from OlivOS.core.core import diagnoseAPI
from OlivOS.core.L10N import L10NAPI

modelName = 'updateAPI'

UPDATE_URL = 'https://api.oliva.icu/olivosver/'
CHANNELS = ('latest', 'beta')
MAX_UPDATE_SIZE = 512 * 1024 * 1024
CHECK_TIMEOUT = 20
# Allow slow continuous transfers; socket timeouts still cover stalled connections.
DOWNLOAD_TIMEOUT = 30 * 60
DOWNLOAD_BUDGET = 45 * 60
PROGRESS_INTERVAL = 0.25
OFFER_LIFETIME = 300
UPDATE_ASSETS = {
    'windows-x64-gui': 'OlivOS-Win.zip',
    'windows-x64-cli': 'OlivOS-Win-CLI.zip',
    'windows-arm64-gui': 'OlivOS-Win-arm64.zip',
    'windows-arm64-cli': 'OlivOS-Win-CLI-arm64.zip',
    'linux-x64-cli': 'OlivOS-Linux.zip',
    'linux-arm64-cli': 'OlivOS-Linux-arm64.zip',
    'macos-x64-cli': 'OlivOS-MacOS.zip',
    'macos-arm64-cli': 'OlivOS-MacOS-arm64.zip',
}
_VERSION = re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)')
_STAGE = {'ci': 0, 'beta': 1, 'rc': 2, 'latest': 3}
_Offer = namedtuple('_Offer', 'id expires channel current artifact')
# The core serializes checks, channel changes and install preparation.
_offer = None


def version_order(version):
    match = _VERSION.fullmatch(version) if isinstance(version, str) and len(version) <= 61 else None
    if not match:
        raise ValueError(L10NAPI.t('invalid update version'))
    return tuple(map(int, match.groups()))


def _release_stage(tag, version, channel):
    # 渠道是下载源，不是发行阶段。latest 也可以提供 RC；非标准历史标签才按渠道回退。
    name = tag[1:] if tag.startswith('v') else tag
    if name == version:
        return _STAGE['latest'], None
    if name == version + '-ci':
        return _STAGE['ci'], None
    match = re.fullmatch(re.escape(version) + r'-(beta|rc)\.(0|[1-9][0-9]*)', name)
    if match:
        return _STAGE[match[1]], int(match[2])
    return _STAGE[channel], None


def compare_update(current, version, channel, artifact, target_channel):
    if artifact['svn'] < current['svn']:
        return -1
    if artifact['tag'] == current['tag']:
        return 0
    installed = version_order(version)
    target = version_order(artifact['version'])
    if installed != target:
        return 1 if target > installed else -1
    old_stage, old_number = _release_stage(current['tag'], version, channel)
    new_stage, new_number = _release_stage(artifact['tag'], version, target_channel)
    if old_stage != new_stage:
        return 1 if new_stage > old_stage else -1
    if old_number is not None and new_number is not None and old_number != new_number:
        return 1 if new_number > old_number else -1
    return int(artifact['svn'] > current['svn'])


def update_identity():
    return olivos_booter.release_identity()


def current_tag(identity):
    # 源码标识只用于展示，不能作为可自更新的发行身份。
    if identity:
        return identity['tag']
    if olivos_booter.is_source():
        return OlivOS.infoAPI.OlivOS_Version + '-src'
    return OlivOS.infoAPI.OlivOS_Version


def update_receipt():
    return olivos_booter.runtime_info().get('update_request_id')


def update_settings(root='.'):
    identity = update_identity()
    default = 'beta' if identity and olivos_booter.release_channel() == 'beta' else 'latest'
    status = {'channel': default, 'current_tag': current_tag(identity),
              'supported': bool(identity and olivos_booter.runtime_info().get('update_supported')),
              'error': None}
    try:
        value = json.loads((Path(root) / 'conf' / 'update.json').read_text(encoding='utf-8'))
        if not isinstance(value, dict) or value.get('channel') not in CHANNELS:
            raise ValueError(L10NAPI.t('invalid update settings'))
        status['channel'] = value['channel']
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError):
        status['error'] = L10NAPI.t('Unable to read update settings; check conf/update.json')
    return status


def save_channel(channel, root='.'):
    if channel not in CHANNELS:
        raise ValueError(L10NAPI.t('invalid update channel'))
    directory = Path(root) / 'conf'
    directory.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=directory, prefix='.update-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(json.dumps({'channel': channel}) + '\n')
        os.replace(temp, directory / 'update.json')
    finally:
        with suppress(FileNotFoundError):
            os.unlink(temp)


def validate_url(url, asset=None):
    parts = urlsplit(url) if isinstance(url, str) and len(url) <= 4096 else None
    if (not parts or parts.scheme != 'https' or not parts.hostname or parts.username is not None
            or parts.password is not None or (asset is not None and PurePosixPath(parts.path).name != asset)):
        raise ValueError(L10NAPI.t('invalid update URL'))


def select_artifact(metadata, channel, platform_key):
    if (not isinstance(metadata, dict) or type(metadata.get('schema')) is not int or metadata['schema'] != 2
            or channel not in CHANNELS or metadata.get('channel') != channel):
        raise ValueError(L10NAPI.t('invalid update source or channel'))
    tag, version, svn = metadata.get('tag'), metadata.get('version'), metadata.get('svn')
    if (not isinstance(tag, str) or not tag or len(tag) > 255 or any(c.isspace() or not c.isprintable() for c in tag)
            or re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-ci', tag)):
        raise ValueError(L10NAPI.t('invalid release tag'))
    version_order(version)
    if type(svn) is not int or svn <= 0:
        raise ValueError(L10NAPI.t('invalid update version'))
    platforms = metadata.get('platforms')
    artifact = platforms.get(platform_key) if isinstance(platforms, dict) else None
    asset = UPDATE_ASSETS.get(platform_key)
    if asset is None or not isinstance(artifact, dict) or artifact.get('asset') != asset:
        raise ValueError(L10NAPI.t('no update artifact for this platform'))
    mirrors = artifact.get('mirrors')
    if not isinstance(mirrors, list) or len(mirrors) > 8:
        raise ValueError(L10NAPI.t('invalid update mirrors'))
    urls = (artifact.get('url'), *mirrors)
    for url in urls:
        validate_url(url, asset)
    return {'tag': tag, 'version': version, 'svn': svn, 'platform': platform_key, 'urls': urls}


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled.is_set():
        raise olivos_booter.UpdateCancelled(L10NAPI.t('Update stopped'))


@contextmanager
def _interruptible_read(response, cancelled):
    # A slow trickle can keep iter_content waiting for a full chunk indefinitely
    # without hitting the socket's inactivity timeout. Wake that read on stop;
    # the download worker still owns closing the response and deleting the stage.
    sock = None
    if cancelled is not None:
        with suppress(AttributeError):
            sock = response.raw.connection.sock
        if sock is None:
            # With Connection: close, only the HTTP response still owns the socket.
            with suppress(AttributeError):
                sock = response.raw._fp.fp.raw._sock
    if not isinstance(sock, socket.socket):
        yield
        return
    finished = threading.Event()

    def interrupt():
        while not finished.wait(0.1):
            if cancelled.is_set():
                with suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
                    if os.name == 'nt':
                        # Winsock shutdown alone does not wake select(), and the
                        # response's makefile keeps a normal socket.close() deferred.
                        socket.close(sock.detach())
                return

    watcher = threading.Thread(target=interrupt, daemon=True)
    watcher.start()
    try:
        yield
    finally:
        finished.set()
        watcher.join()


@contextmanager
def update_response(url, deadline, cancelled=None):
    # Validate every redirect before sending a request; requests' default auto-follow is too late.
    for _ in range(5):
        _check_cancelled(cancelled)
        validate_url(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(L10NAPI.t('update download timed out'))
        timeout = (min(5, remaining), min(10, remaining))
        with req.get(url, stream=True, allow_redirects=False, timeout=timeout) as response:
            _check_cancelled(cancelled)
            if response.is_redirect:
                url = urljoin(url, response.headers['Location'])
                continue
            response.raise_for_status()
            with _interruptible_read(response, cancelled):
                yield response
            return
    raise ValueError(L10NAPI.t('too many update redirects'))


def _report_progress(progress, status, **fields):
    if progress is not None:
        # A full or closed UI queue must not abort staging or trigger a mirror retry.
        with suppress(Exception):
            progress(status, **fields)


def _download_size(response, limit):
    # iter_content yields decoded bytes, not necessarily the length on the wire.
    headers = response.headers
    if headers.get('Transfer-Encoding') or headers.get('Content-Encoding', 'identity').lower() != 'identity':
        return None
    length = headers.get('Content-Length')
    if isinstance(length, str) and re.fullmatch(r'[0-9]{1,10}', length.strip()):
        size = int(length)
        if 0 < size <= limit:
            return size
    return None


def read_update(response, deadline, limit, write, progress=None, attempt=1, cancelled=None):
    _check_cancelled(cancelled)
    size = _download_size(response, limit) if progress is not None else None
    next_report = 0
    sample_at = None
    speed = {}
    reported = 0
    total = 0
    for chunk in response.iter_content(min(limit, 64 * 1024)):
        _check_cancelled(cancelled)
        total += len(chunk)
        if total > limit:
            raise ValueError(L10NAPI.t('update response is too large'))
        now = time.monotonic()
        if now > deadline:
            raise TimeoutError(L10NAPI.t('update download timed out'))
        write(chunk)
        if progress is not None and total > reported and now >= next_report:
            if size is not None and total > size:
                size = None
            # 在下载线程内采样，浏览器刷新和控制队列延迟不影响速度。每个镜像独立计速。
            if sample_at is not None:
                speed['speed_bps'] = round((total - reported) / (now - sample_at))
            sample_at = now
            _report_progress(progress, 'downloading', attempt=attempt, downloaded=total, total=size, **speed)
            reported = total
            next_report = now + PROGRESS_INTERVAL
        _check_cancelled(cancelled)
    _check_cancelled(cancelled)
    if progress is not None and (total != reported or (size is not None and size != total)):
        _report_progress(progress, 'downloading', attempt=attempt, downloaded=total,
                         total=size if size == total else None, **speed)


def fetch_artifact(channel, platform_key, cancelled=None):
    deadline = time.monotonic() + CHECK_TIMEOUT
    for attempt in range(2):
        data = bytearray()
        try:
            with update_response(UPDATE_URL + channel + '/', deadline, cancelled) as response:
                read_update(response, deadline, 128 * 1024, data.extend, cancelled=cancelled)
            break
        except req.Timeout:
            _check_cancelled(cancelled)
            if attempt or time.monotonic() >= deadline:
                raise
    return select_artifact(json.loads(data), channel, platform_key)


class UpdateDownloadError(ValueError):
    """All download locations failed; contains no URL paths, query strings or response bodies."""


def download_artifact(artifact, directory, progress=None, cancelled=None):
    directory = Path(directory)
    archive_path = directory / 'download.zip'
    windows = artifact['platform'].startswith('windows-')
    names = ('OlivOS.exe', 'OlivOS_debug.exe') if windows else ('OlivOS', 'OlivOS.bin')
    expires = time.monotonic() + DOWNLOAD_BUDGET
    failures = []
    for attempt, url in enumerate(artifact['urls'], 1):
        _check_cancelled(cancelled)
        deadline = min(expires, time.monotonic() + DOWNLOAD_TIMEOUT)
        _report_progress(progress, 'downloading', attempt=attempt, downloaded=0, total=None)
        candidate = None
        try:
            with update_response(url, deadline, cancelled) as response, archive_path.open('wb') as output:
                read_update(response, deadline, MAX_UPDATE_SIZE, output.write, progress, attempt, cancelled)
            _check_cancelled(cancelled)
            _report_progress(progress, 'extracting')
            _check_cancelled(cancelled)
            with zipfile.ZipFile(archive_path) as archive:
                members = []
                for item in archive.infolist():
                    _check_cancelled(cancelled)
                    path = PurePosixPath(item.filename)
                    if path.is_absolute() or '..' in path.parts or '\\' in item.filename or ':' in item.filename:
                        raise ValueError(L10NAPI.t('unsafe path in update ZIP'))
                    if stat.S_ISLNK(item.external_attr >> 16):
                        raise ValueError(L10NAPI.t('symbolic link in update ZIP'))
                    if str(path) in names:
                        members.append(item)
                if len(members) != 1 or members[0].is_dir() or not 0 < members[0].file_size <= MAX_UPDATE_SIZE:
                    raise ValueError(L10NAPI.t('update executable is missing or invalid'))
                member = members[0]
                if stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG):
                    raise ValueError(L10NAPI.t('update executable is not a regular file'))
                candidate = directory / ('OlivOS.exe' if windows else PurePosixPath(member.filename).name)
                with archive.open(member) as source, candidate.open('xb') as output:
                    while True:
                        _check_cancelled(cancelled)
                        chunk = source.read(64 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
            _check_cancelled(cancelled)
            candidate.chmod(0o700)
            return str(candidate)
        except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error) as error:
            if candidate is not None:
                with suppress(FileNotFoundError):
                    candidate.unlink()
            _check_cancelled(cancelled)
            detail = type(error).__name__
            if isinstance(error, req.HTTPError) and error.response is not None:
                detail = 'HTTP %d' % error.response.status_code
            failures.append('%s: %s' % (urlsplit(url).hostname, detail))
            if time.monotonic() >= expires:
                break
        finally:
            with suppress(FileNotFoundError):
                archive_path.unlink()
    raise UpdateDownloadError(L10NAPI.t('all update download locations failed ({0})', '; '.join(failures)))


def check_update(request, control_queue):
    global _offer
    channel = request.get('channel')
    if channel is not None:
        try:
            save_channel(channel)
        except (OSError, ValueError):
            publish_result(control_queue, 'update_check_result', request, 'settings_error',
                           error=L10NAPI.t('Unable to save the update channel; check permissions on conf/update.json'))
            return
    settings = update_settings()
    if _offer is not None and (settings['error'] or settings['channel'] != _offer.channel):
        _offer = None
    info = {'channel': settings['channel'], 'current_tag': settings['current_tag']}
    if settings['error']:
        info['error'] = settings['error']
    status = 'settings_error' if settings['error'] else 'unsupported'
    if settings['supported'] and not settings['error']:
        current = update_identity()
        channel = settings['channel']
        try:
            artifact = fetch_artifact(channel, current['platform'])
            order = compare_update(current, OlivOS.infoAPI.OlivOS_Version,
                                   olivos_booter.release_channel() or 'latest', artifact, channel)
            status = 'ahead' if order < 0 else 'latest'
            if order > 0:
                now = time.monotonic()
                if (_offer is not None and now < _offer.expires
                        and (current, artifact) == (_offer.current, _offer.artifact)):
                    candidate_id = _offer.id
                else:
                    candidate_id = secrets.token_urlsafe(24)
                _offer = _Offer(candidate_id, now + OFFER_LIFETIME, channel, current, artifact)
                info.update(candidate_id=candidate_id, tag=artifact['tag'], install_tag=artifact['tag'])
                status = 'available'
            else:
                _offer = None
        except (OSError, ValueError, RecursionError, req.RequestException):
            status = 'error'
    if status == 'unsupported':
        OlivOS.bootAPI.logG(3, L10NAPI.t('This installation does not support automatic updates.'))
    else:
        OlivOS.bootAPI.logG(2, L10NAPI.t('OlivOS update check result: {0}', status))
    publish_result(control_queue, 'update_check_result', request, status, **info)


def prepare_install(request, control_queue, cancelled=None):
    global _offer
    status = 'stale'
    info = {}
    try:
        _check_cancelled(cancelled)
        settings = update_settings()
        if not settings['supported']:
            status = 'unsupported'
            return
        if not olivos_booter.runtime_info().get('ready'):
            status = 'initializing'
            return
        if settings['error'] or _offer is None:
            return
        candidate_id, expires, channel, current, artifact = _offer
        if (request.get('candidate_id') != candidate_id or time.monotonic() >= expires
                or settings['channel'] != channel or update_identity() != current):
            return
        _offer = None
        progress = partial(publish_result, control_queue, 'update_progress', request,
                           install_tag=artifact['tag'], channel=channel)
        _report_progress(progress, 'checking')
        _check_cancelled(cancelled)
        if fetch_artifact(channel, current['platform'], cancelled) != artifact:
            return
        _check_cancelled(cancelled)
        directory = olivos_booter.new_update_directory()
        try:
            candidate = download_artifact(artifact, directory, progress, cancelled)
            _check_cancelled(cancelled)
            _report_progress(progress, 'preparing')
            _check_cancelled(cancelled)
        except (OSError, ValueError, RuntimeError):
            shutil.rmtree(directory)
            raise
        # The launcher owns the stage from preflight onwards, including cancellation.
        olivos_booter.prepare_update(candidate, request_id=request.get('request_id'), cancelled=cancelled,
                                     on_elevation=lambda: _report_progress(progress, 'authorizing'))
        info['install_tag'] = artifact['tag']
        status = 'prepared'
    except (OSError, ValueError, RuntimeError, req.RequestException) as error:
        if cancelled is not None and cancelled.is_set():
            status = 'cancelled'
        elif isinstance(error, olivos_booter.UpdateCancelled):
            status = 'uac_cancelled'
            OlivOS.bootAPI.logG(2, L10NAPI.t('Windows authorization cancelled. OlivOS is still running.'))
        elif isinstance(error, olivos_booter.UpdatePermissionError):
            status = 'permission_denied'
            OlivOS.bootAPI.logG(4, L10NAPI.t(
                'Cannot replace OlivOS or its backup. Check the installation permissions.'))
        else:
            detail = str(error) if isinstance(error, (olivos_booter.BooterError, UpdateDownloadError)) \
                else type(error).__name__
            OlivOS.bootAPI.logG(4, L10NAPI.t('OlivOS update cancelled: {0}', detail))
            status = 'download_failed' if isinstance(error, UpdateDownloadError) else 'error'
    finally:
        control_queue.put(OlivOS.API.Control.packet('update_prepare_done', {
            'request': request, 'status': status, **info,
        }), block=False)


def publish_result(control_queue, action, request, status, **fields):
    data = {'action': action, 'status': status, 'request_id': request.get('request_id'),
            'started_at': request.get('started_at'), **fields}
    if action == 'update_progress':
        for target in ('webUI', 'nativeWinUI'):
            control_queue.put(OlivOS.API.Control.packet('send', {
                'target': {'type': target, 'fliter': 'rx_only'}, 'data': data,
            }), block=False)
        return
    for target in ('webUI', 'nativeWinUI'):
        # The tray sees availability from all checks; only its own request may pop up a native dialog.
        tray = target == 'nativeWinUI' and request.get('source') == 'tray'
        control_queue.put(OlivOS.API.Control.packet('send', {
            'target': {'type': target}, 'data': dict(data, interactive_tray=tray),
        }), block=False)


def cancel_prepared_update():
    olivos_booter.cancel_update()


def checkResouceFile(
    logger_proc: diagnoseAPI.logger,
    resouce_name: str,
    resouce_api: str,
    filePath: str,
    filePathUpdate: str,
    filePathFORCESKIP: str
):
    logger = loggerGen(logger_proc)
    sleepTime = 2
    architecture_num = platform.architecture()[0]

    logger(2, L10NAPI.t('will check {0} lib after {1}s ...', resouce_name, sleepTime, prefix=modelName))
    time.sleep(sleepTime)

    for i in range(1):
        fMD5 = None
        fMD5Update = None
        flagFORCESKIP = False
        flagAlreadyLatest = False
        fMD5 = checkFileMD5(filePath)
        logger(2, L10NAPI.t('check {0} lib patch [{1}] md5: [{2}]', resouce_name, filePath, str(fMD5), prefix=modelName))  # noqa: E501

        flagFORCESKIP = os.path.exists(filePathFORCESKIP)

        if not flagFORCESKIP:
            apiJsonData = OlivOS.updateAPI.GETHttpJson2Dict(resouce_api)
            fMD5UpdateTarget = None
            fMD5UpdateUrl = None
            try:
                fMD5UpdateTarget = apiJsonData['version'][resouce_name][architecture_num]['md5']
                fMD5UpdateUrl = apiJsonData['version'][resouce_name][architecture_num]['path']
            except Exception:
                fMD5UpdateTarget = None
            if (
                apiJsonData is not None
                and fMD5UpdateTarget is not None
                and fMD5UpdateUrl is not None
            ):
                logger(2, L10NAPI.t(
                              'check {0} lib patch target md5: [{1}]',
                              resouce_name,
                              str(fMD5UpdateTarget),
                              prefix=modelName))
                if fMD5UpdateTarget != fMD5:
                    logger(2, L10NAPI.t('download new {0} lib ...', resouce_name, prefix=modelName))
                    if OlivOS.updateAPI.GETHttpFile(fMD5UpdateUrl, filePathUpdate):
                        logger(2, L10NAPI.t('download new {0} lib done', resouce_name, prefix=modelName))
                        fMD5Update = checkFileMD5(filePathUpdate)
                        logger(2, L10NAPI.t(
                                      'check {0} lib patch [{1}] md5: [{2}]',
                                      resouce_name,
                                      filePathUpdate,
                                      str(fMD5Update),
                                      prefix=modelName))
                    else:
                        fMD5Update = None
                        logger(
                            4, L10NAPI.t(
                                   'download new {0} lib FAILED! md5 check FAILED!',
                                   resouce_name,
                                   prefix=modelName)
                        )
                else:
                    flagAlreadyLatest = True
            else:
                logger(
                    4, L10NAPI.t('download {0} lib patch FAILED! try later please!', resouce_name, prefix=modelName)
                )
                fMD5Update = None

            if flagAlreadyLatest:
                logger(2, L10NAPI.t('{0} lib already latest!', resouce_name, prefix=modelName))
            elif fMD5UpdateTarget is not None and fMD5Update != fMD5UpdateTarget:
                logger(
                    4, L10NAPI.t('download {0} lib patch FAILED! try later please!', resouce_name, prefix=modelName)
                )
            elif fMD5Update is not None and fMD5 != fMD5Update:
                logger(
                    3, L10NAPI.t(
                           'update {0} lib patch [{1}] -> [{2}]',
                           resouce_name,
                           filePathUpdate,
                           filePath,
                           prefix=modelName)
                )
                shutil.copyfile(src=filePathUpdate, dst=filePath)
                os.remove(filePathUpdate)
                logger(2, L10NAPI.t('update {0} lib patch done!', resouce_name, prefix=modelName))
            else:
                logger(2, L10NAPI.t('{0} lib already latest!', resouce_name, prefix=modelName))
        else:
            logger(3, L10NAPI.t('{0} lib update FORCESKIP!', resouce_name, prefix=modelName))
        break


def checkFileMD5(filePath):
    res = None
    if os.path.exists(filePath):
        with open(filePath, 'rb') as fp:
            fObj = fp.read()
            res = hashlib.md5(fObj).hexdigest()
    return res


def loggerGen(logger_proc: 'diagnoseAPI.logger|None'):
    def logF(log_level, log_message, log_segment=None):
        if type(logger_proc) is diagnoseAPI.logger:
            logger_proc.log(
                log_level=log_level,
                log_message=log_message,
                log_segment=log_segment
            )
    return logF


def GETHttpJson2Dict(url):
    msg_res = None
    res = None
    send_url = url
    headers = {
        'Content-Type': 'application/json',
        'User-Agent': OlivOS.infoAPI.OlivOS_Header_UA
    }
    try:
        msg_res = req.request("GET", send_url, headers=headers, timeout=60, proxies=OlivOS.webTool.get_system_proxy())
        res = json.loads(msg_res.text)
    except Exception:
        pass
    return res


def GETHttpFile(url, path):
    res = False
    send_url = url
    headers = {
        'User-Agent': OlivOS.infoAPI.OlivOS_Header_UA
    }
    try:
        msg_res = req.request(
            "GET", send_url, headers=headers, proxies=OlivOS.webTool.get_system_proxy(),
            timeout=OlivOS.webTool.OlivOS_http_timeout_transfer
        )
        releaseToDirForFile(path)
        with open(path, 'wb+') as tmp:
            tmp.write(msg_res.content)
        if msg_res.status_code in [200, 300]:
            res = True
        else:
            res = False
    except Exception:
        res = False
    return res


def clearFile(path):
    try:
        if os.path.isfile(path):
            os.remove(path)
    except Exception:
        pass


def releaseDir(dir_path):
    if not os.path.exists(dir_path):
        os.makedirs(dir_path)


def removeDir(dir_path):
    try:
        if os.path.exists(dir_path):
            shutil.rmtree(dir_path)
    except Exception:
        try:
            if os.path.exists(dir_path):
                os.remove(dir_path)
        except Exception:
            pass


def releaseToDir(dir_path):
    tmp_path_list = dir_path.rstrip('/').split('/')
    for tmp_path_list_index in range(len(tmp_path_list)):
        if tmp_path_list[tmp_path_list_index] != '':
            releaseDir('/'.join(tmp_path_list[:tmp_path_list_index + 1]))


def releaseToDirForFile(dir_path):
    tmp_path_list = dir_path.rstrip('/').split('/')
    if len(tmp_path_list) > 0:
        tmp_path_list = tmp_path_list[:-1]
    for tmp_path_list_index in range(len(tmp_path_list)):
        if tmp_path_list[tmp_path_list_index] != '':
            releaseDir('/'.join(tmp_path_list[:tmp_path_list_index + 1]))


def unZipFile(src, dst):
    with zipfile.ZipFile(src, 'r', zipfile.ZIP_DEFLATED) as z:
        z.extractall(dst)
