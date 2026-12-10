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
import sys
import platform
import re
import stat
import threading
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import olivos_booter
import time
import requests as req
import json
import shutil
import zipfile
import hashlib

import OlivOS
from OlivOS.core.core import diagnoseAPI
from OlivOS.core.L10N import L10NAPI

modelName = 'updateAPI'

update_bat_name = 'tmp.bat'
UPDATE_URL = 'https://api.oliva.icu/olivosver/'
BUILD_FIELDS = ('protocol', 'os', 'arch', 'variant', 'packager', 'python_implementation',
                'python_version', 'debug', 'layout')
MAX_UPDATE_SIZE = 512 * 1024 * 1024
_update_lock = threading.Lock()
_prepared_update = None


def select_artifact(metadata, current):
    try:
        artifacts = metadata['version']['OlivOS'].get('artifacts', [])
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError('invalid update index') from error
    if not isinstance(artifacts, list):
        raise ValueError('invalid update artifact list')
    if not current:
        return None
    matching = []
    for artifact in artifacts:
        if not isinstance(artifact, dict) or not isinstance(artifact.get('build'), dict):
            continue
        build = artifact['build']
        if all(field in current and build.get(field) == current[field] for field in BUILD_FIELDS):
            if type(build.get('svn')) is not int or not isinstance(build.get('version'), str):
                raise ValueError('invalid update version')
            validate_artifact(artifact)
            matching.append(artifact)
    return max(matching, key=lambda item: item['build']['svn']) if matching else None


def validate_artifact(artifact):
    path = artifact.get('path')
    if not isinstance(path, str):
        raise ValueError('invalid update URL')
    url = urlsplit(path)
    name = artifact.get('executable', '')
    if url.scheme != 'https' or not url.hostname or url.username or url.password:
        raise ValueError('invalid update URL')
    if (not isinstance(name, str) or not name or name in ('.', '..')
            or '/' in name or '\\' in name or ':' in name):
        raise ValueError('invalid update executable')
    for field in ('sha256', 'executable_sha256'):
        if not isinstance(artifact.get(field), str) or not re.fullmatch(r'[0-9a-fA-F]{64}', artifact[field]):
            raise ValueError('missing update integrity information')


def download_artifact(artifact, directory):
    validate_artifact(artifact)
    directory = Path(directory)
    archive_path = directory / 'download.zip'
    digest = hashlib.sha256()
    total = 0
    with req.get(artifact['path'], stream=True, timeout=30) as response:
        response.raise_for_status()
        if urlsplit(response.url).scheme != 'https':
            raise ValueError('insecure update redirect')
        with archive_path.open('wb') as output:
            for chunk in response.iter_content(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPDATE_SIZE:
                    raise ValueError('update archive is too large')
                digest.update(chunk)
                output.write(chunk)
    if digest.hexdigest() != artifact['sha256'].lower():
        raise ValueError('update archive integrity check failed')
    candidate = directory / artifact['executable']
    with zipfile.ZipFile(archive_path) as archive:
        members = [item for item in archive.infolist()
                   if str(PurePosixPath(item.filename)) == artifact['executable']]
        if len(members) != 1 or members[0].is_dir() or members[0].file_size > MAX_UPDATE_SIZE:
            raise ValueError('update executable is missing or invalid')
        if stat.S_ISLNK(members[0].external_attr >> 16):
            raise ValueError('update executable is a symbolic link')
        with archive.open(members[0]) as source, candidate.open('wb') as output:
            shutil.copyfileobj(source, output)
    with candidate.open('rb') as source:
        digest = hashlib.sha256()
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != artifact['executable_sha256'].lower():
        raise ValueError('update executable integrity check failed')
    candidate.chmod(0o700)
    archive_path.unlink()
    return str(candidate)


def OlivOSUpdateReplace(logger_proc):
    return _prepared_update is not None


def cancel_prepared_update():
    global _prepared_update
    _prepared_update = None
    olivos_booter.cancel_update()


def OlivOSUpdateGet(logger_proc, flagChackOnly=False, control_queue=None):
    global _prepared_update
    started = time.time()
    status = 'unsupported'
    result = False
    info = olivos_booter.runtime_info()
    acquired = flagChackOnly or _update_lock.acquire(blocking=False)
    try:
        if not acquired:
            status = 'busy'
        elif info.get('update_supported'):
            metadata = GETHttpJson2Dict(UPDATE_URL)
            if metadata is None:
                raise ValueError('update API is unavailable')
            artifact = select_artifact(metadata, info['build'])
            status = 'unavailable' if artifact is None else 'latest'
            if artifact is not None and artifact['build']['svn'] > OlivOS.infoAPI.OlivOS_SVN:
                status = 'available'
                if not flagChackOnly:
                    directory = olivos_booter.new_update_directory()
                    candidate = download_artifact(artifact, directory)
                    _prepared_update = olivos_booter.prepare_update(
                        candidate, artifact['executable_sha256'].lower(), artifact['build'])
                    result = True
            logger_proc.log(2, L10NAPI.t('OlivOS update check result: {0}', status))
    except (OSError, ValueError, RuntimeError, req.RequestException, zipfile.BadZipFile) as error:
        status = 'error'
        detail = type(error).__name__ if isinstance(error, req.RequestException) else str(error)
        logger_proc.log(4, L10NAPI.t('OlivOS update cancelled: {0}', detail))
        if not flagChackOnly:
            cancel_prepared_update()
    finally:
        if acquired and not flagChackOnly:
            _update_lock.release()
        if control_queue is not None:
            if status == 'available':
                control_queue.put(OlivOS.API.Control.packet('send', {
                    'target': {'type': 'nativeWinUI'}, 'data': {'action': 'show_update'},
                }), block=False)
            control_queue.put(OlivOS.API.Control.packet('send', {
                'target': {'type': 'webUI'},
                'data': {'action': 'update_check_result', 'status': status, 'started_at': started},
            }), block=False)
    return result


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


def clear_bat():
    try:
        if os.path.isfile(update_bat_name):
            os.remove(update_bat_name)
    except Exception:
        pass


def clearFile(path):
    try:
        if os.path.isfile(path):
            os.remove(path)
    except Exception:
        pass


def get_exe_name():
    res = None
    for exe_this in ['OlivOS.exe', 'OlivOS_debug.exe']:
        if sys.executable.endswith(exe_this):
            res = exe_this
            break
    return res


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
