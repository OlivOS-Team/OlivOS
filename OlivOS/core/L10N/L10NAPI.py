# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/L10NAPI.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import contextvars
import copy
import os

import OlivOS

LANGUAGE_ENV = 'OLIVOS_LANGUAGE'
_CONFIG_LANGUAGE_MARKER_ENV = '_OLIVOS_LANGUAGE_FROM_CONFIG'
_REQUEST_LANGUAGE = contextvars.ContextVar('olivos_request_language', default=None)


def normalize_language_tag(raw):
    return OlivOS.L10NDataAPI.normalize_language_tag(raw)


def detect_system_language():
    return OlivOS.L10NDataAPI.detect_system_language()


def available_languages():
    return list(OlivOS.L10NDataAPI.dictL10NSTR.keys())


def get_language():
    '''请求级语言优先，未设置时使用进程语言。'''
    return _REQUEST_LANGUAGE.get() or OlivOS.L10NDataAPI.flagL10NSelection


def use_request_language(language):
    '''为当前请求选择语言；返回的 token 必须交给 reset_request_language。'''
    if language not in OlivOS.L10NDataAPI.dictL10NSTR:
        return None
    return _REQUEST_LANGUAGE.set(language)


def reset_request_language(token):
    if token is not None:
        _REQUEST_LANGUAGE.reset(token)


def is_env_language_override():
    '''判断当前 OLIVOS_LANGUAGE 是否来自外部环境变量或 --lang，而非配置文件内部传播。'''
    raw = os.environ.get(LANGUAGE_ENV)
    if raw not in OlivOS.L10NDataAPI.dictL10NSTR:
        return False
    return os.environ.get(_CONFIG_LANGUAGE_MARKER_ENV) != raw


def get_external_env_language():
    '''读取非配置内部传播的外部 OLIVOS_LANGUAGE（含非法值，供启动期校验与告警）。'''
    raw = os.environ.get(LANGUAGE_ENV)
    if not raw:
        return None
    if os.environ.get(_CONFIG_LANGUAGE_MARKER_ENV) == raw:
        return None
    return raw


def set_language(language, persist_env=True, from_config=False):
    '''切换当前进程语言；返回是否接受该语言。'''
    if language not in OlivOS.L10NDataAPI.dictL10NSTR:
        return False
    OlivOS.L10NDataAPI.flagL10NSelection = language
    if persist_env:
        os.environ[LANGUAGE_ENV] = language
        if from_config:
            os.environ[_CONFIG_LANGUAGE_MARKER_ENV] = language
        else:
            os.environ.pop(_CONFIG_LANGUAGE_MARKER_ENV, None)
    return True


def raw_t(srcWord: str, language=None, prefix: 'str|None' = None):
    '''按源文本查找译文模板而不做位置参数格式化（适用于命名占位符模板）。'''
    flagL10NDefault = OlivOS.L10NDataAPI.flagL10NSelectionDefault
    target = language or get_language()
    if target not in OlivOS.L10NDataAPI.dictL10NSTR:
        target = flagL10NDefault
    default_map = OlivOS.L10NDataAPI.dictL10NSTR[flagL10NDefault]
    for key, default_value in default_map.items():
        if prefix is not None and not key.startswith(prefix):
            continue
        if srcWord == default_value:
            return OlivOS.L10NDataAPI.dictL10NSTR[target].get(key, srcWord)
    return srcWord


def t(srcWord: str, *spec, **kwargs):
    '''按源文本翻译；调用点保持可读，不暴露内部翻译键。'''
    language = kwargs.pop('language', None)
    prefix = kwargs.pop('prefix', None)
    if kwargs:
        raise TypeError('unexpected keyword argument: %s' % next(iter(kwargs)))
    return getTransByL10N(srcWord, list(spec), language or get_language(), prefix)


def getTrans(srcWord: str, spec: list, prefix: 'str|None' = None):
    return getTransByL10N(srcWord, spec, get_language(), prefix)


def getTransByL10N(srcWord: str, spec: list, L10N: str, prefix: 'str|None' = None):
    res = srcWord
    dstWordKey = None
    flagL10N = OlivOS.L10NDataAPI.flagL10NSelectionDefault
    flagL10NDefault = OlivOS.L10NDataAPI.flagL10NSelectionDefault
    if L10N in OlivOS.L10NDataAPI.dictL10NSTR:
        flagL10N = L10N
    for key in OlivOS.L10NDataAPI.dictL10NSTR[flagL10NDefault]:
        if (
            (
                (
                    type(prefix) is str
                    and key.startswith(prefix)
                )
                or type(prefix) is not str
            )
            and srcWord == OlivOS.L10NDataAPI.dictL10NSTR[flagL10NDefault][key]
        ):
            dstWordKey = key
            break
    if (
        dstWordKey is not None
        and flagL10N in OlivOS.L10NDataAPI.dictL10NSTR
        and dstWordKey in OlivOS.L10NDataAPI.dictL10NSTR[flagL10N]
    ):
        res = OlivOS.L10NDataAPI.dictL10NSTR[flagL10N][dstWordKey]
    res = formatSTR(res, spec)
    return res


def getText(key: str, spec: list):
    return getTextByL10N(key, spec, get_language())


def getTextByL10N(key: str, spec: list, L10N: str):
    res = 'N/A'
    flagL10N = OlivOS.L10NDataAPI.flagL10NSelectionDefault
    flagL10NDefault = OlivOS.L10NDataAPI.flagL10NSelectionDefault
    if L10N in OlivOS.L10NDataAPI.dictL10NSTR:
        flagL10N = L10N
    if key in OlivOS.L10NDataAPI.dictL10NSTR[flagL10N]:
        res = formatSTR(OlivOS.L10NDataAPI.dictL10NSTR[flagL10N][key], spec)
    elif key in OlivOS.L10NDataAPI.dictL10NSTR[flagL10NDefault]:
        res = formatSTR(OlivOS.L10NDataAPI.dictL10NSTR[flagL10NDefault][key], spec)
    return res


def formatSTR(value: str, spec: list):
    res = value
    specRes = copy.deepcopy(spec)
    try:
        for i in range(OlivOS.L10NDataAPI.formatOffsetLimit):
            try:
                res = res.format(*specRes)
                break
            except Exception:
                specResLen = len(specRes)
                specRes.append('{%d}' % specResLen)
    except Exception:
        res = value
    return res
