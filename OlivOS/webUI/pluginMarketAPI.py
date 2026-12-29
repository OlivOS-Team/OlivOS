# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/webUI/pluginMarketAPI.py
@Author    :   OlivOS-Team
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 插件市场配置、多源目录缓存、镜像测速与断点续传下载任务
'''

import copy
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

import requests
from flask import abort, g, jsonify, request

from OlivOS.core.info import infoAPI
from OlivOS.core.L10N import L10NAPI
from . import pluginFileAPI

MARKET_CONFIG_PATH = 'conf/plugin_market.json'
MARKET_DOWNLOAD_DIR = 'plugin/tmp/webui-market-dl'
OFFICIAL_SOURCE_ID = 'olivos-official'
OFFICIAL_SOURCE_URL = 'https://plugin.olivos.run/api/v1/feed/index.html'
OFFICIAL_FALLBACK_URLS = [
    'https://cdn.jsdelivr.net/gh/OlivOS-Team/OlivOSPluginHub@market-index-jsdelivr/api/v1/feed/index.html',
    'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/market-index/api/v1/feed/index.html',
]
# Backward-compatible alias; new code should use OFFICIAL_FALLBACK_URLS.
OFFICIAL_FALLBACK_URL = OFFICIAL_FALLBACK_URLS[0]
LEGACY_OFFICIAL_FALLBACK_URL = 'https://olivos-team.github.io/OlivOSPluginHub/api/v1/feed/index.html'
PROVIDER_SOURCE_ID = 'provider-override'
ENV_DOWNLOAD_MODE = 'OLIVOS_MARKET_DOWNLOAD_MODE'
ENV_PROVIDER_SOURCE_URL = 'OLIVOS_MARKET_PROVIDER_SOURCE_URL'

MAX_REDIRECTS = 5
MAX_INDEX_BYTES = 16 * 1024 * 1024
MAX_DETAIL_BYTES = 4 * 1024 * 1024
DEFAULT_TTL_SECONDS = 3600
CIRCUIT_BREAKER_SECONDS = 5 * 60
PROBE_CACHE_SECONDS = 15 * 60
PART_RETENTION_SECONDS = 24 * 3600
RTT_PRIORITY_BAND_MS = 80
MAX_CONCURRENT_DOWNLOADS = 3
MAX_RECENT_TASKS = 64
DOWNLOAD_CHUNK_SIZE = 64 * 1024
MAX_BUNDLE_TAGS = 8
MAX_BUNDLE_PLUGINS = 128
MAX_BUNDLE_MAINTAINERS = 20
MAX_BUNDLE_EXTRA_LINKS = 8

SOURCE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')
BUNDLE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9-]{1,47}$')
GITHUB_USERNAME_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$')
SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
NAMESPACE_RE = re.compile(r'^[A-Za-z_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff]{0,127}$')
CONTENT_RANGE_RE = re.compile(r'^bytes\s+(\d+)-(\d+)/(\d+|\*)$', re.I)

TRUST_TIERS = ('official', 'verified', 'community')
PLUGIN_STATUSES = ('active', 'deprecated', 'unlisted', 'blocked')
CATEGORIES = ('core', 'trpg', 'utility', 'entertainment', 'admin', 'adapter', 'webui', 'other')
CATEGORY_ALIASES = {
    'core': 'core', '核心组件': 'core',
    'trpg': 'trpg', '跑团与规则': 'trpg',
    'utility': 'utility', '实用工具': 'utility',
    'entertainment': 'entertainment', '娱乐互动': 'entertainment',
    'admin': 'admin', '群管与运维': 'admin',
    'adapter': 'adapter', '平台扩展': 'adapter',
    'protocol': 'adapter', '协议供应': 'adapter', '平台与桥接': 'adapter',
    'webui': 'webui', '界面增强': 'webui',
    'other': 'other', '其他': 'other',
}

BUILTIN_OFFICIAL_SOURCE = {
    'id': OFFICIAL_SOURCE_ID,
    'name': 'OlivOS 官方插件源',
    'url': OFFICIAL_SOURCE_URL,
    'fallback_urls': list(OFFICIAL_FALLBACK_URLS),
    'builtin': True,
    'enabled': True,
    'priority': 10,
    'allow_private_network': False,
    'allow_proxy_rewrite': True,
}

BUILTIN_MIRRORS_DOC = {
    'schema_version': 1,
    'updated_at': '2026-12-22T00:00:00Z',
    'probe': {
        'github_raw_target': 'https://raw.githubusercontent.com/OlivOS-Team/OlivOSPluginHub/main/config/probe.txt',
        'github_release_target': (
            'https://github.com/OlivOS-Team/OlivOSPluginHub/releases/download/probe/probe.bin'
        ),
        'expected_sha256': 'b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9',
        'max_bytes': 4096,
        'timeout_ms': 4000,
    },
    'mirrors': [
        {
            'id': 'direct',
            'name': 'GitHub 直连',
            'type': 'direct',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'raw_only',
            'region': 'global',
            'priority': 100,
            'enabled': True,
            'note': '海外网络或本地已开启全局代理时推荐',
        },
        {
            'id': 'gh-proxy-com',
            'name': 'GH-Proxy (gh-proxy.com)',
            'type': 'prefix',
            'base_url': 'https://gh-proxy.com/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 10,
            'enabled': True,
            'note': '公共加速节点，由客户端按 SHA-256 强制验签防篡改',
        },
        {
            'id': 'ghfast-top',
            'name': 'GHFast (ghfast.top)',
            'type': 'prefix',
            'base_url': 'https://ghfast.top/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 20,
            'enabled': True,
            'note': '公共加速节点',
        },
        {
            'id': 'gh-proxy-org',
            'name': 'GH-Proxy (gh-proxy.org)',
            'type': 'prefix',
            'base_url': 'https://gh-proxy.org/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 30,
            'enabled': True,
            'note': '公共加速节点，由客户端按 SHA-256 强制验签防篡改',
        },
        {
            'id': 'fastgit-cc',
            'name': 'FastGit (fastgit.cc)',
            'type': 'prefix',
            'base_url': 'https://fastgit.cc/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 40,
            'enabled': True,
            'note': '公共加速节点',
        },
        {
            'id': 'hub-ddayh',
            'name': 'Hub Ddayh (hub.ddayh.com)',
            'type': 'prefix',
            'base_url': 'https://hub.ddayh.com/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 50,
            'enabled': True,
            'note': '公共加速节点',
        },
        {
            'id': 'gh-monlor',
            'name': 'GH Monlor (gh.monlor.com)',
            'type': 'prefix',
            'base_url': 'https://gh.monlor.com/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 60,
            'enabled': True,
            'note': '公共加速节点',
        },
        {
            'id': 'xsadwsd-kdns-fr',
            'name': 'KDNS (xsadwsd.kdns.fr)',
            'type': 'prefix',
            'base_url': 'https://xsadwsd.kdns.fr/',
            'applies_to': ['github.com', 'raw.githubusercontent.com'],
            'cors_hint': 'supported',
            'region': 'cn',
            'priority': 70,
            'enabled': True,
            'note': '公共加速节点',
        },
    ],
}

DEFAULT_MARKET_CONFIG = {
    'schema_version': 1,
    'download_mode': 'frontend',
    'allow_prerelease': False,
    'auto_suggest_fallback': True,
    'default_target_dir': '',
    'sources': [copy.deepcopy(BUILTIN_OFFICIAL_SOURCE)],
    'source_preferences': {},
    'mirror': {
        'strategy': 'auto',
        'selected_id': '',
        'custom_mirrors': [],
    },
    'backend_network': {
        'proxy_mode': 'system',
        'custom_proxy': '',
        'timeout_seconds': 30,
    },
    'frontend_network': {
        'timeout_seconds': 30,
    },
}


class MarketError(ValueError):
    http_status = 400
    code = 'market_error'

    def __init__(self, message, *, http_status=None, code=None, errors=None):
        super().__init__(message)
        if http_status is not None:
            self.http_status = http_status
        if code is not None:
            self.code = code
        self.errors = errors or []


class MarketSecurityError(MarketError):
    http_status = 403
    code = 'market_security_error'


class MarketNotFoundError(MarketError):
    http_status = 404
    code = 'market_not_found'


class MarketConflictError(MarketError):
    http_status = 409
    code = 'market_conflict'


class MarketUpstreamError(MarketError):
    http_status = 502
    code = 'market_upstream_error'


def utc_now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def validate_https_url(url):
    """校验 URL 必须为合法 https:// 地址且不含内嵌凭据。"""
    if not isinstance(url, str) or not url.strip() or any(ch.isspace() for ch in url):
        raise MarketError(L10NAPI.t('Market URL must be a valid https:// address'))
    try:
        parsed = urlsplit(url)
    except ValueError as exc:
        raise MarketError(L10NAPI.t('Market URL must be a valid https:// address')) from exc
    if parsed.scheme.lower() != 'https' or not parsed.hostname:
        raise MarketError(L10NAPI.t('Market URL must be a valid https:// address'))
    if parsed.username is not None or parsed.password is not None or '@' in (parsed.netloc or ''):
        raise MarketSecurityError(L10NAPI.t('Market URL must not contain embedded credentials'))
    try:
        port = parsed.port
    except ValueError as exc:
        raise MarketError(L10NAPI.t('Market URL must be a valid https:// address')) from exc
    if port is not None and not 1 <= port <= 65535:
        raise MarketError(L10NAPI.t('Market URL must be a valid https:// address'))
    return url


def origin_of(url):
    try:
        parsed = urlsplit(url)
        if not parsed.scheme or not parsed.hostname:
            return ''
        port = parsed.port
    except ValueError:
        return ''
    host = parsed.hostname.lower()
    default_port = 443 if parsed.scheme.lower() == 'https' else 80
    if port and port != default_port:
        return f'{parsed.scheme.lower()}://{host}:{port}'
    return f'{parsed.scheme.lower()}://{host}'


def sanitize_url_host(url):
    """提取不含凭据和敏感查询参数的主机标识，供错误卡片展示。"""
    try:
        parsed = urlsplit(url)
        if parsed.hostname:
            return parsed.hostname.lower()
    except ValueError:
        pass
    return 'unknown-host'


_PROXY_DEFAULT_PORTS = {
    'http': 80,
    'https': 443,
    'socks4': 1080,
    'socks4a': 1080,
    'socks5': 1080,
    'socks5h': 1080,
}


def _normalize_ip(ip_value):
    text = str(ip_value).strip().strip('[]').split('%', 1)[0]
    ip = ipaddress.ip_address(text)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def is_non_public_ip(ip_value):
    ip = _normalize_ip(ip_value)
    return (
        not ip.is_global
        or ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def resolve_host_ips(hostname, port=443):
    clean = (hostname or '').strip().strip('[]')
    if not clean:
        raise MarketError(L10NAPI.t('Market URL must be a valid https:// address'))
    try:
        ip = ipaddress.ip_address(clean.split('%', 1)[0])
        return [str(ip)]
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(clean, port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise MarketUpstreamError(
            L10NAPI.t('Unable to resolve market host {0}', clean)
        ) from exc
    resolved = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and sockaddr[0] not in resolved:
            resolved.append(sockaddr[0])
    if not resolved:
        raise MarketUpstreamError(L10NAPI.t('Unable to resolve market host {0}', clean))
    return resolved


def verify_url_target(url, *, allow_private_network=False, resolver=None):
    validate_https_url(url)
    parsed = urlsplit(url)
    hostname = (parsed.hostname or '').lower()
    if allow_private_network:
        return url
    if hostname == 'localhost' or hostname.endswith('.localhost'):
        raise MarketSecurityError(
            L10NAPI.t('Market request blocked: private or loopback address is not allowed ({0})', hostname)
        )
    lookup = resolve_host_ips if resolver is None else resolver
    ips = lookup(hostname, parsed.port or 443)
    for ip_str in ips:
        try:
            blocked = is_non_public_ip(ip_str)
        except ValueError:
            blocked = True
        if blocked:
            raise MarketSecurityError(
                L10NAPI.t('Market request blocked: private or loopback address is not allowed ({0})', hostname)
            )
    return url


def _select_request_proxy(session, url):
    """解析 session 对当前 URL 实际命中的代理地址（含 custom 与 system 环境代理）。"""
    session_proxies = getattr(session, 'proxies', None)
    proxies = dict(session_proxies) if isinstance(session_proxies, dict) else {}
    if getattr(session, 'trust_env', False):
        if hasattr(session, 'merge_environment_settings'):
            try:
                merged = session.merge_environment_settings(url, {}, None, None, None)
                proxies = dict(merged.get('proxies') or {})
            except Exception:
                pass
        else:
            env_proxies = requests.utils.get_environ_proxies(url, no_proxy=proxies.get('no_proxy'))
            for key, value in env_proxies.items():
                proxies.setdefault(key, value)
    if not proxies:
        return None
    selected = requests.utils.select_proxy(url, proxies)
    if isinstance(selected, str) and selected.strip():
        return selected.strip()
    return None


def _peer_matches_proxy(peer, proxy_url, *, proxy_resolver=None):
    """判断底层 socket 对端是否为本次请求显式命中的代理端点，避免误杀本地/内网代理。"""
    if not proxy_url or not isinstance(peer, tuple) or not peer:
        return False
    try:
        peer_ip = _normalize_ip(peer[0])
    except ValueError:
        return False
    peer_port = peer[1] if len(peer) >= 2 and isinstance(peer[1], int) else None

    candidate = proxy_url.strip()
    if '://' not in candidate:
        candidate = requests.utils.prepend_scheme_if_needed(candidate, 'http')
    try:
        parsed = urlsplit(candidate)
        proxy_port = parsed.port
    except ValueError:
        return False
    proxy_host = (parsed.hostname or '').strip().strip('[]')
    if not proxy_host:
        return False
    if proxy_port is None:
        proxy_port = _PROXY_DEFAULT_PORTS.get((parsed.scheme or '').lower())
    if proxy_port is None:
        return False
    if peer_port is not None and peer_port != proxy_port:
        return False

    try:
        return peer_ip == _normalize_ip(proxy_host)
    except ValueError:
        pass

    lookup = resolve_host_ips if proxy_resolver is None else proxy_resolver
    try:
        resolved_ips = lookup(proxy_host, proxy_port)
    except (MarketError, OSError):
        return False
    for ip_str in resolved_ips:
        try:
            if peer_ip == _normalize_ip(ip_str):
                return True
        except ValueError:
            continue
    return False


def _check_connected_peer(response, allow_private_network, *, proxy_url=None, proxy_resolver=None):
    if allow_private_network:
        return
    raw = getattr(response, 'raw', None)
    conn = getattr(raw, '_connection', None) or getattr(raw, 'connection', None)
    sock = getattr(conn, 'sock', None)
    if sock is None or not hasattr(sock, 'getpeername'):
        return
    try:
        peer = sock.getpeername()
    except OSError:
        return
    if isinstance(peer, tuple) and peer:
        if proxy_url and _peer_matches_proxy(peer, proxy_url, proxy_resolver=proxy_resolver):
            return
        try:
            blocked = is_non_public_ip(peer[0])
        except ValueError:
            blocked = True
        if blocked:
            raise MarketSecurityError(
                L10NAPI.t('Market request blocked: private or loopback address is not allowed ({0})', str(peer[0]))
            )


def create_http_session(network_conf=None):
    conf = network_conf or {}
    session = requests.Session()
    proxy_mode = conf.get('proxy_mode', 'system')
    custom_proxy = (conf.get('custom_proxy') or '').strip()
    if proxy_mode == 'direct':
        session.trust_env = False
        session.proxies = {}
    elif proxy_mode == 'custom' and custom_proxy:
        session.trust_env = False
        session.proxies = {'http': custom_proxy, 'https': custom_proxy}
    else:
        session.trust_env = True
    session.headers.update({'User-Agent': f'OlivOS-PluginMarket/{infoAPI.OlivOS_Version_Short}'})
    return session


def request_with_redirects(
    session,
    method,
    url,
    *,
    headers=None,
    timeout=30,
    stream=True,
    allow_private_network=False,
    max_redirects=MAX_REDIRECTS,
    allowed_origins=None,
    resolver=None,
    proxy_resolver=None,
):
    """逐跳校验 HTTPS、凭据、来源白名单与 SSRF，最多跟随 max_redirects 跳。"""
    current_url = url
    current_method = method
    clean_headers = dict(headers or {})
    for forbidden in ('Authorization', 'Cookie', 'X-Auth-Token'):
        clean_headers.pop(forbidden, None)

    for hop in range(max_redirects + 1):
        verify_url_target(current_url, allow_private_network=allow_private_network, resolver=resolver)
        if allowed_origins is not None and origin_of(current_url) not in allowed_origins:
            raise MarketSecurityError(
                L10NAPI.t('Market detail URL is outside the allowed source origin')
            )
        proxy_url = _select_request_proxy(session, current_url)
        response = session.request(
            current_method,
            current_url,
            headers=clean_headers,
            timeout=timeout,
            stream=stream,
            allow_redirects=False,
        )
        try:
            _check_connected_peer(
                response,
                allow_private_network,
                proxy_url=proxy_url,
                proxy_resolver=proxy_resolver,
            )
        except BaseException:
            response.close()
            raise
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get('Location', '').strip()
            response.close()
            if not location:
                raise MarketUpstreamError(L10NAPI.t('Market server returned an invalid redirect'))
            if hop >= max_redirects:
                raise MarketSecurityError(
                    L10NAPI.t('Market request exceeded the maximum redirect limit ({0})', max_redirects)
                )
            current_url = urljoin(current_url, location)
            if response.status_code == 303 and current_method not in ('GET', 'HEAD'):
                current_method = 'GET'
            continue
        return response, current_url
    raise MarketSecurityError(
        L10NAPI.t('Market request exceeded the maximum redirect limit ({0})', max_redirects)
    )


def _read_bounded_bytes(response, max_bytes):
    chunks = []
    total = 0
    try:
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise MarketError(L10NAPI.t('Market response exceeded the size limit'))
            chunks.append(chunk)
    finally:
        response.close()
    return b''.join(chunks)


def _safe_https_or_empty(value):
    if not isinstance(value, str) or not value.strip():
        return ''
    try:
        return validate_https_url(value.strip())
    except MarketError:
        return ''


def _resolve_categories(category, tags):
    result = []
    mapped_category = CATEGORY_ALIASES.get(category)
    if mapped_category:
        result.append(mapped_category)
    elif category:
        result.append(category)
    for tag in tags:
        mapped = CATEGORY_ALIASES.get(tag)
        if mapped and mapped not in result:
            result.append(mapped)
    return result or ['other']


def _normalize_asset(raw):
    asset = raw if isinstance(raw, dict) else {}
    direct_urls = []
    if isinstance(asset.get('direct_urls'), list):
        for item in asset['direct_urls'][:20]:
            cleaned = _safe_https_or_empty(item)
            if cleaned and cleaned not in direct_urls:
                direct_urls.append(cleaned)
    size = asset.get('size', 0)
    if type(size) is not int or size < 0:
        size = 0
    sha = asset.get('sha256', '')
    sha = sha.lower() if isinstance(sha, str) and SHA256_RE.fullmatch(sha.lower()) else ''
    return {
        'filename': asset.get('filename') if isinstance(asset.get('filename'), str) else '',
        'size': size,
        'sha256': sha,
        'origin_url': _safe_https_or_empty(asset.get('origin_url')),
        'direct_urls': direct_urls,
        'allow_proxy_rewrite': bool(asset.get('allow_proxy_rewrite')),
    }


def _normalize_dependencies(raw):
    deps = raw if isinstance(raw, dict) else {}

    def norm_plugins(items):
        out = []
        if not isinstance(items, list):
            return out
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('namespace'), str) or not item['namespace']:
                continue
            min_svn = item.get('min_svn')
            max_svn = item.get('max_svn')
            out.append({
                'namespace': item['namespace'],
                'min_svn': min_svn if type(min_svn) is int and min_svn >= 0 else None,
                'min_version': item.get('min_version') if isinstance(item.get('min_version'), str) else '',
                'max_svn': max_svn if type(max_svn) is int and max_svn >= 0 else None,
                'reason': item.get('reason') if isinstance(item.get('reason'), str) else '',
            })
        return out

    conflicts = []
    if isinstance(deps.get('conflicts'), list):
        for item in deps['conflicts']:
            if isinstance(item, dict) and isinstance(item.get('namespace'), str) and item['namespace']:
                conflicts.append({
                    'namespace': item['namespace'],
                    'reason': item.get('reason') if isinstance(item.get('reason'), str) else '',
                })

    python_list = []
    if isinstance(deps.get('python'), list):
        for item in deps['python']:
            if not isinstance(item, dict) or not isinstance(item.get('package'), str) or not item['package']:
                continue
            pkg = item['package']
            raw_imp = item.get('import_name')
            imp = raw_imp if isinstance(raw_imp, str) and raw_imp else pkg
            python_list.append({
                'package': pkg,
                'import_name': imp,
                'specifier': item.get('specifier') if isinstance(item.get('specifier'), str) else '',
                'optional': bool(item.get('optional')),
                'builtin_expected': bool(item.get('builtin_expected')),
                'reason': item.get('reason') if isinstance(item.get('reason'), str) else '',
            })

    return {
        'plugins': norm_plugins(deps.get('plugins')),
        'optional_plugins': norm_plugins(deps.get('optional_plugins')),
        'conflicts': conflicts,
        'python': python_list,
    }


def _normalize_version(raw):
    if not isinstance(raw, dict):
        return None
    svn = raw.get('svn')
    comp_svn = raw.get('compatible_svn')
    min_svn = raw.get('min_olivos_svn')
    max_svn = raw.get('max_olivos_svn')
    return {
        'channel': 'beta' if raw.get('channel') == 'beta' else 'stable',
        'version': raw.get('version') if isinstance(raw.get('version'), str) else '',
        'svn': svn if type(svn) is int and svn >= 0 else None,
        'tag': raw.get('tag') if isinstance(raw.get('tag'), str) else '',
        'published_at': raw.get('published_at') if isinstance(raw.get('published_at'), str) else '',
        'compatible_svn': comp_svn if type(comp_svn) is int and comp_svn >= 0 else None,
        'min_olivos_svn': min_svn if type(min_svn) is int and min_svn >= 0 else 0,
        'max_olivos_svn': max_svn if type(max_svn) is int and max_svn >= 0 else None,
        'asset': _normalize_asset(raw.get('asset')),
        **({'dependencies': _normalize_dependencies(raw['dependencies'])}
           if isinstance(raw.get('dependencies'), dict) else {}),
        'changelog': raw.get('changelog') if isinstance(raw.get('changelog'), str) else '',
    }


def _normalize_latest(raw):
    latest = raw if isinstance(raw, dict) else {}
    features = latest.get('features') if isinstance(latest.get('features'), dict) else {}
    audit = latest.get('audit') if isinstance(latest.get('audit'), dict) else {}
    binaries = [
        item for item in (audit.get('binary_files') or [])
        if isinstance(item, str)
    ] if isinstance(audit.get('binary_files'), list) else []
    svn = latest.get('svn')
    comp_svn = latest.get('compatible_svn')
    min_svn = latest.get('min_olivos_svn')
    max_svn = latest.get('max_olivos_svn')
    prio = latest.get('priority')
    return {
        'channel': 'beta' if latest.get('channel') == 'beta' else 'stable',
        'version': latest.get('version') if isinstance(latest.get('version'), str) else '',
        'svn': svn if type(svn) is int and svn >= 0 else None,
        'tag': latest.get('tag') if isinstance(latest.get('tag'), str) else '',
        'published_at': latest.get('published_at') if isinstance(latest.get('published_at'), str) else '',
        'compatible_svn': comp_svn if type(comp_svn) is int and comp_svn >= 0 else None,
        'min_olivos_svn': min_svn if type(min_svn) is int and min_svn >= 0 else 0,
        'min_olivos_version': (
            latest.get('min_olivos_version') if isinstance(latest.get('min_olivos_version'), str) else ''
        ),
        'max_olivos_svn': max_svn if type(max_svn) is int and max_svn >= 0 else None,
        'priority': prio if type(prio) is int else 0,
        'message_mode': latest.get('message_mode') if isinstance(latest.get('message_mode'), str) else '',
        'support': latest.get('support') if isinstance(latest.get('support'), list) else [],
        'features': {
            'has_webui': bool(features.get('has_webui')),
            'has_menu': bool(features.get('has_menu')),
            'has_schedule': bool(features.get('has_schedule')),
        },
        'asset': _normalize_asset(latest.get('asset')),
        'dependencies': _normalize_dependencies(latest.get('dependencies')),
        'audit': {
            'has_binaries': bool(audit.get('has_binaries') or binaries),
            'binary_files': binaries,
            'checked_at': audit.get('checked_at') if isinstance(audit.get('checked_at'), str) else '',
            'ci_passed': bool(audit.get('ci_passed')),
        },
    }


def normalize_plugin_entry(raw):
    if not isinstance(raw, dict):
        return None
    namespace = raw.get('namespace')
    if not isinstance(namespace, str) or not namespace.strip():
        return None
    namespace = namespace.strip()
    category = raw.get('category') if isinstance(raw.get('category'), str) and raw.get('category') else 'other'
    tags = [tag for tag in (raw.get('tags') or []) if isinstance(tag, str)] if isinstance(raw.get('tags'), list) else []
    links_raw = raw.get('links') if isinstance(raw.get('links'), dict) else {}
    raw_tier = raw.get('trust_tier')
    trust_tier = raw_tier if isinstance(raw_tier, str) and raw_tier else 'community'
    status = raw.get('status') if isinstance(raw.get('status'), str) and raw.get('status') else 'active'
    versions = []
    if isinstance(raw.get('versions'), list):
        for ver in raw['versions']:
            norm_ver = _normalize_version(ver)
            if norm_ver is not None:
                versions.append(norm_ver)
    return {
        'namespace': namespace,
        'name': raw.get('name') if isinstance(raw.get('name'), str) and raw.get('name') else namespace,
        'author': raw.get('author') if isinstance(raw.get('author'), str) else '',
        'summary': raw.get('summary') if isinstance(raw.get('summary'), str) else '',
        'category': category,
        'categories': _resolve_categories(category, tags),
        'tags': tags,
        'license': raw.get('license') if isinstance(raw.get('license'), str) else '',
        'trust_tier': trust_tier,
        'status': status,
        'status_reason': raw.get('status_reason') if isinstance(raw.get('status_reason'), str) else '',
        'icon_url': _safe_https_or_empty(raw.get('icon_url')),
        'links': {
            'homepage': _safe_https_or_empty(links_raw.get('homepage')),
            'repository': _safe_https_or_empty(links_raw.get('repository')),
            'docs': _safe_https_or_empty(links_raw.get('docs')),
            'issues': _safe_https_or_empty(links_raw.get('issues')),
            'forum': _safe_https_or_empty(links_raw.get('forum')),
        },
        'detail_url': _safe_https_or_empty(raw.get('detail_url')),
        'latest': _normalize_latest(raw.get('latest')),
        'versions': versions,
    }


def _normalize_bundle_tags(raw_tags):
    tags = []
    if isinstance(raw_tags, list):
        for tag in raw_tags:
            if isinstance(tag, str):
                cleaned = tag.strip()
                if cleaned and cleaned not in tags:
                    tags.append(cleaned)
                    if len(tags) >= MAX_BUNDLE_TAGS:
                        break
    return tags


def _normalize_bundle_plugins(raw_plugins):
    plugins = []
    seen = set()
    if not isinstance(raw_plugins, list):
        return plugins
    for item in raw_plugins:
        if not isinstance(item, dict):
            continue
        namespace = item.get('namespace')
        if not isinstance(namespace, str):
            continue
        namespace = namespace.strip()
        if not namespace or not NAMESPACE_RE.fullmatch(namespace) or namespace in seen:
            continue
        seen.add(namespace)
        note = item.get('note').strip() if isinstance(item.get('note'), str) else ''
        optional = item.get('optional') if isinstance(item.get('optional'), bool) else False
        plugins.append({
            'namespace': namespace,
            'note': note,
            'optional': optional,
        })
        if len(plugins) >= MAX_BUNDLE_PLUGINS:
            break
    return plugins


def normalize_bundle_summary(raw):
    if not isinstance(raw, dict):
        return None
    bundle_id = raw.get('bundle_id')
    if not isinstance(bundle_id, str):
        return None
    bundle_id = bundle_id.strip()
    if not bundle_id or not BUNDLE_ID_RE.fullmatch(bundle_id):
        return None
    raw_name = raw.get('name')
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else bundle_id
    summary = raw.get('summary') if isinstance(raw.get('summary'), str) else ''
    tags = _normalize_bundle_tags(raw.get('tags'))
    plugins = _normalize_bundle_plugins(raw.get('plugins'))
    detail_url = _safe_https_or_empty(raw.get('detail_url'))
    return {
        'bundle_id': bundle_id,
        'name': name,
        'summary': summary,
        'tags': tags,
        'plugins': plugins,
        'detail_url': detail_url,
    }


def normalize_bundle_detail(raw, summary=None):
    if not isinstance(raw, dict):
        raise MarketUpstreamError(L10NAPI.t('Market bundle detail format is invalid'))
    if type(raw.get('schema_version')) is not int or raw.get('schema_version') != 1:
        raise MarketUpstreamError(L10NAPI.t('Market bundle detail format is invalid'))
    base = copy.deepcopy(summary) if isinstance(summary, dict) else {}
    expected_id = base.get('bundle_id', '')
    expected_id = expected_id.strip() if isinstance(expected_id, str) else ''
    raw_bundle_id = raw.get('bundle_id')
    if not isinstance(raw_bundle_id, str) or not BUNDLE_ID_RE.fullmatch(raw_bundle_id.strip()):
        raise MarketUpstreamError(L10NAPI.t('Market bundle detail format is invalid'))
    bundle_id = raw_bundle_id.strip()
    if expected_id and bundle_id != expected_id:
        raise MarketUpstreamError(L10NAPI.t('Market bundle detail format is invalid'))

    if 'plugins' in raw:
        if not isinstance(raw['plugins'], list):
            raise MarketUpstreamError(L10NAPI.t('Market bundle detail format is invalid'))
        plugins = _normalize_bundle_plugins(raw['plugins'])
    else:
        plugins = _normalize_bundle_plugins(base.get('plugins'))

    raw_name = raw.get('name')
    base_name = base.get('name')
    if isinstance(raw_name, str) and raw_name.strip():
        name = raw_name.strip()
    elif isinstance(base_name, str) and base_name.strip():
        name = base_name.strip()
    else:
        name = bundle_id

    raw_summary = raw.get('summary')
    base_summary = base.get('summary')
    if isinstance(raw_summary, str) and raw_summary.strip():
        summary_text = raw_summary
    elif isinstance(base_summary, str):
        summary_text = base_summary
    else:
        summary_text = ''

    if isinstance(raw.get('description'), str) and raw['description'].strip():
        description = raw['description']
    else:
        description = summary_text

    tags = _normalize_bundle_tags(raw['tags']) if isinstance(raw.get('tags'), list) else _normalize_bundle_tags(
        base.get('tags')
    )

    maintainers = []
    if isinstance(raw.get('maintainers'), list):
        for item in raw['maintainers']:
            if isinstance(item, dict):
                m_name = item.get('name').strip() if isinstance(item.get('name'), str) else ''
                raw_gh = item.get('github').strip() if isinstance(item.get('github'), str) else ''
                m_github = raw_gh if GITHUB_USERNAME_RE.fullmatch(raw_gh) else ''
                m_url = _safe_https_or_empty(item.get('url'))
                if not (m_name or m_github or m_url):
                    continue
                maintainers.append({
                    'name': m_name,
                    'github': m_github,
                    'url': m_url,
                })
            elif isinstance(item, str) and item.strip():
                maintainers.append({
                    'name': item.strip(),
                    'github': '',
                    'url': '',
                })
            if len(maintainers) >= MAX_BUNDLE_MAINTAINERS:
                break

    links_raw = raw.get('links') if isinstance(raw.get('links'), dict) else {}
    base_links = base.get('links') if isinstance(base.get('links'), dict) else {}
    links = {}
    for key in ('homepage', 'repository', 'docs', 'issues', 'forum'):
        links[key] = _safe_https_or_empty(links_raw.get(key)) or _safe_https_or_empty(base_links.get(key))
    extra_links_count = 0
    for key, val in links_raw.items():
        if key in links or not isinstance(key, str) or not SOURCE_ID_RE.fullmatch(key):
            continue
        cleaned = _safe_https_or_empty(val)
        if cleaned:
            links[key] = cleaned
            extra_links_count += 1
            if extra_links_count >= MAX_BUNDLE_EXTRA_LINKS:
                break

    # 详情响应体不得覆盖索引阶段已经过同源白名单校验的 detail_url。
    detail_url = _safe_https_or_empty(base.get('detail_url'))
    return {
        'schema_version': 1,
        'source_id': base.get('source_id', '') if isinstance(base.get('source_id'), str) else '',
        'source_name': base.get('source_name', '') if isinstance(base.get('source_name'), str) else '',
        'bundle_id': bundle_id,
        'name': name,
        'summary': summary_text,
        'description': description,
        'tags': tags,
        'maintainers': maintainers,
        'links': links,
        'plugins': plugins,
        'detail_url': detail_url,
        'generated_at': raw.get('generated_at') if isinstance(raw.get('generated_at'), str) else '',
    }


def normalize_market_index(raw, fallback_source_id='', fallback_name=''):
    if not isinstance(raw, dict) or raw.get('schema_version') != 1 or not isinstance(raw.get('plugins'), list):
        raise MarketUpstreamError(L10NAPI.t('Market feed format is invalid'))
    ttl = raw.get('ttl_seconds', DEFAULT_TTL_SECONDS)
    if type(ttl) is not int or ttl < 0:
        ttl = DEFAULT_TTL_SECONDS
    ttl = min(ttl, 86400)
    plugins = []
    seen = set()
    for item in raw['plugins']:
        normalized = normalize_plugin_entry(item)
        if normalized is None or normalized['namespace'] in seen:
            continue
        seen.add(normalized['namespace'])
        plugins.append(normalized)
    bundles = []
    seen_bundles = set()
    if isinstance(raw.get('bundles'), list):
        for item in raw['bundles']:
            normalized_bundle = normalize_bundle_summary(item)
            if normalized_bundle is None or normalized_bundle['bundle_id'] in seen_bundles:
                continue
            seen_bundles.add(normalized_bundle['bundle_id'])
            bundles.append(normalized_bundle)
    return {
        'schema_version': 1,
        'source_id': (
            raw.get('source_id')
            if isinstance(raw.get('source_id'), str) and raw.get('source_id')
            else fallback_source_id
        ),
        'name': raw.get('name') if isinstance(raw.get('name'), str) and raw.get('name') else fallback_name,
        'description': raw.get('description') if isinstance(raw.get('description'), str) else '',
        'maintainer': raw.get('maintainer') if isinstance(raw.get('maintainer'), str) else '',
        'homepage': _safe_https_or_empty(raw.get('homepage')),
        'generated_at': raw.get('generated_at') if isinstance(raw.get('generated_at'), str) else '',
        'ttl_seconds': ttl,
        'mirrors_url': _safe_https_or_empty(raw.get('mirrors_url')),
        'plugins': plugins,
        'bundles': bundles,
    }


def normalize_plugin_detail(raw, summary):
    if not isinstance(raw, dict):
        raise MarketUpstreamError(L10NAPI.t('Market plugin detail format is invalid'))
    base = copy.deepcopy(summary)
    if isinstance(raw.get('description'), str) and raw['description'].strip():
        description = raw['description']
    else:
        description = base.get('summary', '')
    maintainers = []
    if isinstance(raw.get('maintainers'), list):
        for item in raw['maintainers']:
            if not isinstance(item, dict):
                continue
            maintainers.append({
                'name': item.get('name') if isinstance(item.get('name'), str) else '',
                'github': item.get('github') if isinstance(item.get('github'), str) else '',
                'url': _safe_https_or_empty(item.get('url')),
            })
    screenshots = []
    if isinstance(raw.get('screenshots'), list):
        for item in raw['screenshots'][:20]:
            cleaned = _safe_https_or_empty(item)
            if cleaned:
                screenshots.append(cleaned)
    versions = base['versions']
    if isinstance(raw.get('versions'), list) and raw['versions']:
        parsed_versions = [_normalize_version(item) for item in raw['versions']]
        parsed_versions = [item for item in parsed_versions if item is not None]
        if parsed_versions:
            versions = parsed_versions
    latest = _normalize_latest(raw['latest']) if isinstance(raw.get('latest'), dict) else base['latest']
    links_raw = raw.get('links') if isinstance(raw.get('links'), dict) else {}
    links = dict(base['links'])
    for key in ('homepage', 'repository', 'docs', 'issues', 'forum'):
        candidate = _safe_https_or_empty(links_raw.get(key))
        if candidate:
            links[key] = candidate
    return {
        'schema_version': 1,
        'source_id': base.get('source_id', ''),
        'source_name': base.get('source_name', ''),
        'namespace': base['namespace'],
        'name': raw.get('name') if isinstance(raw.get('name'), str) and raw.get('name') else base['name'],
        'author': raw.get('author') if isinstance(raw.get('author'), str) and raw.get('author') else base['author'],
        'summary': (
            raw.get('summary') if isinstance(raw.get('summary'), str) and raw.get('summary') else base['summary']
        ),
        'description': description,
        'category': base['category'],
        'categories': base['categories'],
        'tags': base['tags'],
        'license': (
            raw.get('license') if isinstance(raw.get('license'), str) and raw.get('license') else base['license']
        ),
        'trust_tier': base['trust_tier'],
        'status': base['status'],
        'status_reason': base['status_reason'],
        'icon_url': _safe_https_or_empty(raw.get('icon_url')) or base['icon_url'],
        'links': links,
        'maintainers': maintainers,
        'screenshots': screenshots,
        'generated_at': raw.get('generated_at') if isinstance(raw.get('generated_at'), str) else '',
        'latest': latest,
        'versions': versions,
    }


def _validate_mirror_entry(raw):
    if not isinstance(raw, dict):
        raise MarketError(L10NAPI.t('Market mirror entry must be an object'))
    mirror_id = raw.get('id')
    if not isinstance(mirror_id, str) or not SOURCE_ID_RE.fullmatch(mirror_id):
        raise MarketError(L10NAPI.t('Invalid market mirror id'))
    name = raw.get('name')
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise MarketError(L10NAPI.t('Invalid market mirror name'))
    mtype = raw.get('type')
    if mtype not in ('direct', 'prefix', 'template'):
        raise MarketError(L10NAPI.t('Invalid market mirror type'))
    applies_to = raw.get('applies_to', ['github.com', 'raw.githubusercontent.com'])
    if (not isinstance(applies_to, list) or not applies_to
            or any(not isinstance(h, str) or not h.strip() for h in applies_to)):
        raise MarketError(L10NAPI.t('Mirror applies_to must be a non-empty list of hostnames'))
    cors_hint = raw.get('cors_hint', 'unknown')
    if cors_hint not in ('supported', 'blocked', 'raw_only', 'unknown'):
        raise MarketError(L10NAPI.t('Invalid market mirror cors_hint'))
    priority = raw.get('priority', 50)
    if type(priority) is not int or not 0 <= priority <= 1000:
        raise MarketError(L10NAPI.t('Mirror priority must be an integer between 0 and 1000'))
    enabled = raw.get('enabled', True)
    if not isinstance(enabled, bool):
        raise MarketError(L10NAPI.t('Mirror enabled must be a boolean'))
    entry = {
        'id': mirror_id,
        'name': name.strip(),
        'type': mtype,
        'applies_to': [h.strip().lower() for h in applies_to],
        'cors_hint': cors_hint,
        'region': raw.get('region', 'custom') if isinstance(raw.get('region'), str) else 'custom',
        'priority': priority,
        'enabled': enabled,
        'note': raw.get('note', '') if isinstance(raw.get('note'), str) else '',
    }
    if mtype == 'prefix':
        base_url = validate_https_url(raw.get('base_url', ''))
        entry['base_url'] = base_url if base_url.endswith('/') else base_url + '/'
    elif mtype == 'template':
        template = raw.get('template', '')
        if not isinstance(template, str) or not any(key in template for key in ('{url}', '{url_encoded}')):
            raise MarketError(L10NAPI.t('Template mirror must contain a URL placeholder'))
        probe_expanded = template.replace('{url_encoded}', 'https%3A%2F%2Fgithub.com').replace(
            '{url}', 'https://github.com'
        )
        validate_https_url(probe_expanded)
        entry['template'] = template
    return entry


def _validate_target_dir_value(value):
    if not isinstance(value, str):
        raise MarketError(L10NAPI.t('default_target_dir must be a string'))
    clean = value.strip()
    if not clean:
        return ''
    parts = clean.split('/')
    if len(parts) > pluginFileAPI.MAX_DEPTH or not all(pluginFileAPI._safe_name(part) for part in parts):
        raise MarketError(L10NAPI.t('Invalid default_target_dir path'))
    return clean


def _validate_proxy_url(proxy):
    if not isinstance(proxy, str):
        raise MarketError(L10NAPI.t('Invalid backend proxy URL'))
    clean = proxy.strip()
    if not clean:
        return ''
    if any(ch.isspace() for ch in clean):
        raise MarketError(L10NAPI.t('Invalid backend proxy URL'))
    try:
        parsed = urlsplit(clean)
        port = parsed.port
    except ValueError as exc:
        raise MarketError(L10NAPI.t('Invalid backend proxy URL')) from exc
    if parsed.scheme.lower() not in ('http', 'https', 'socks5', 'socks5h') or not parsed.hostname:
        raise MarketError(L10NAPI.t('Invalid backend proxy URL'))
    if port is not None and not 1 <= port <= 65535:
        raise MarketError(L10NAPI.t('Invalid backend proxy URL'))
    return clean


def validate_and_normalize_market_config(raw, *, restore_missing_builtin=False):
    if not isinstance(raw, dict):
        raise MarketError(L10NAPI.t('Market config must be a JSON object'))
    download_mode = raw.get('download_mode', 'frontend')
    if download_mode not in ('frontend', 'backend'):
        raise MarketError(L10NAPI.t('download_mode must be frontend or backend'))
    allow_prerelease = raw.get('allow_prerelease', False)
    auto_suggest_fallback = raw.get('auto_suggest_fallback', True)
    if not isinstance(allow_prerelease, bool) or not isinstance(auto_suggest_fallback, bool):
        raise MarketError(L10NAPI.t('Market boolean settings must be booleans'))
    default_target_dir = _validate_target_dir_value(raw.get('default_target_dir', ''))

    raw_sources = raw.get('sources')
    if raw_sources is None and restore_missing_builtin:
        raw_sources = [copy.deepcopy(BUILTIN_OFFICIAL_SOURCE)]
    if not isinstance(raw_sources, list):
        raise MarketError(L10NAPI.t('Market sources must be a list'))

    sources = []
    seen_ids = set()
    has_official = False
    for item in raw_sources:
        if not isinstance(item, dict):
            raise MarketError(L10NAPI.t('Market source entry must be an object'))
        if item.get('ephemeral') is True or item.get('id') == PROVIDER_SOURCE_ID:
            continue
        source_id = item.get('id')
        if not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id):
            raise MarketError(L10NAPI.t('Invalid market source id'))
        if source_id in seen_ids:
            raise MarketError(L10NAPI.t('Duplicate market source id: {0}', source_id))
        seen_ids.add(source_id)
        name = item.get('name', source_id)
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise MarketError(L10NAPI.t('Invalid market source name'))
        url = validate_https_url(item.get('url', ''))
        raw_fallbacks = item.get('fallback_urls', [])
        if not isinstance(raw_fallbacks, list):
            raise MarketError(L10NAPI.t('Source fallback_urls must be a list'))
        fallbacks = []
        for fb in raw_fallbacks[:10]:
            cleaned_fb = validate_https_url(fb)
            if cleaned_fb != url and cleaned_fb not in fallbacks:
                fallbacks.append(cleaned_fb)
        is_official = source_id == OFFICIAL_SOURCE_ID
        if is_official:
            if not fallbacks or fallbacks == [LEGACY_OFFICIAL_FALLBACK_URL]:
                fallbacks = [fb for fb in OFFICIAL_FALLBACK_URLS if fb != url]
            elif LEGACY_OFFICIAL_FALLBACK_URL in fallbacks:
                migrated = []
                for fb in fallbacks:
                    if fb == LEGACY_OFFICIAL_FALLBACK_URL:
                        for default_fb in OFFICIAL_FALLBACK_URLS:
                            if default_fb != url and default_fb not in migrated:
                                migrated.append(default_fb)
                    elif fb not in migrated:
                        migrated.append(fb)
                fallbacks = migrated[:10]
        enabled = item.get('enabled', True)
        allow_private = item.get('allow_private_network', False)
        allow_proxy = item.get('allow_proxy_rewrite', is_official)
        if (
            not isinstance(enabled, bool)
            or not isinstance(allow_private, bool)
            or not isinstance(allow_proxy, bool)
        ):
            raise MarketError(L10NAPI.t('Source enabled and allow_private_network must be booleans'))
        priority = item.get('priority', 100)
        if type(priority) is not int or not -10000 <= priority <= 100000:
            raise MarketError(L10NAPI.t('Source priority must be an integer'))
        if is_official:
            has_official = True
        sources.append({
            'id': source_id,
            'name': name.strip(),
            'url': url,
            'fallback_urls': fallbacks,
            'builtin': is_official,
            'enabled': enabled,
            'priority': priority,
            'allow_private_network': allow_private,
            'allow_proxy_rewrite': allow_proxy,
        })

    if not has_official:
        if restore_missing_builtin:
            sources.insert(0, copy.deepcopy(BUILTIN_OFFICIAL_SOURCE))
        else:
            raise MarketError(L10NAPI.t('Built-in official market source olivos-official cannot be removed'))

    raw_preferences = raw.get('source_preferences', {})
    source_preferences = {}
    if isinstance(raw_preferences, dict):
        for namespace, source_id in list(raw_preferences.items())[:1000]:
            if (
                isinstance(namespace, str)
                and NAMESPACE_RE.fullmatch(namespace)
                and isinstance(source_id, str)
                and source_id in seen_ids
            ):
                source_preferences[namespace] = source_id

    mirror_raw = raw.get('mirror', {})
    if not isinstance(mirror_raw, dict):
        raise MarketError(L10NAPI.t('Market mirror config must be an object'))
    strategy = mirror_raw.get('strategy', 'auto')
    if strategy not in ('auto', 'manual', 'direct'):
        raise MarketError(L10NAPI.t('Mirror strategy must be auto, manual, or direct'))
    selected_id = mirror_raw.get('selected_id', '')
    if not isinstance(selected_id, str):
        raise MarketError(L10NAPI.t('Mirror selected_id must be a string'))
    raw_custom_mirrors = mirror_raw.get('custom_mirrors', [])
    if not isinstance(raw_custom_mirrors, list):
        raise MarketError(L10NAPI.t('custom_mirrors must be a list'))
    custom_mirrors = []
    custom_ids = set()
    for m_item in raw_custom_mirrors[:20]:
        validated_m = _validate_mirror_entry(m_item)
        if validated_m['id'] in custom_ids:
            raise MarketError(L10NAPI.t('Duplicate market mirror id: {0}', validated_m['id']))
        custom_ids.add(validated_m['id'])
        custom_mirrors.append(validated_m)

    net_raw = raw.get('backend_network', {})
    if not isinstance(net_raw, dict):
        raise MarketError(L10NAPI.t('backend_network must be an object'))
    proxy_mode = net_raw.get('proxy_mode', 'system')
    if proxy_mode not in ('system', 'direct', 'custom'):
        raise MarketError(L10NAPI.t('backend_network.proxy_mode must be system, direct, or custom'))
    custom_proxy = _validate_proxy_url(net_raw.get('custom_proxy', ''))
    if proxy_mode == 'custom' and not custom_proxy:
        raise MarketError(L10NAPI.t('custom_proxy is required when proxy_mode is custom'))
    timeout_seconds = net_raw.get('timeout_seconds', 30)
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not 1 <= timeout_seconds <= 300
    ):
        raise MarketError(L10NAPI.t('backend_network.timeout_seconds must be between 1 and 300'))

    frontend_net_raw = raw.get('frontend_network', {})
    if not isinstance(frontend_net_raw, dict):
        raise MarketError(L10NAPI.t('frontend_network must be an object'))
    frontend_timeout_seconds = frontend_net_raw.get('timeout_seconds', 30)
    if (
        isinstance(frontend_timeout_seconds, bool)
        or not isinstance(frontend_timeout_seconds, (int, float))
        or not 1 <= frontend_timeout_seconds <= 300
    ):
        raise MarketError(L10NAPI.t('frontend_network.timeout_seconds must be between 1 and 300'))

    return {
        'schema_version': 1,
        'download_mode': download_mode,
        'allow_prerelease': allow_prerelease,
        'auto_suggest_fallback': auto_suggest_fallback,
        'default_target_dir': default_target_dir,
        'sources': sources,
        'source_preferences': source_preferences,
        'mirror': {
            'strategy': strategy,
            'selected_id': selected_id.strip(),
            'custom_mirrors': custom_mirrors,
        },
        'backend_network': {
            'proxy_mode': proxy_mode,
            'custom_proxy': custom_proxy,
            'timeout_seconds': int(timeout_seconds) if float(timeout_seconds).is_integer() else float(timeout_seconds),
        },
        'frontend_network': {
            'timeout_seconds': (
                int(frontend_timeout_seconds)
                if float(frontend_timeout_seconds).is_integer() else float(frontend_timeout_seconds)
            ),
        },
    }


def market_config_revision(document):
    canonical = json.dumps(document, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def load_market_config_document(root):
    """读取 conf/plugin_market.json；不存在时返回内置默认配置，损坏时返回 (None, error)。"""
    path = Path(root) / MARKET_CONFIG_PATH
    if not path.exists():
        return copy.deepcopy(DEFAULT_MARKET_CONFIG), None
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        document = validate_and_normalize_market_config(raw, restore_missing_builtin=True)
    except (OSError, ValueError) as exc:
        return None, L10NAPI.t(
            'The plugin market config file is invalid; repair conf/plugin_market.json first ({0})',
            str(exc),
        )
    return document, None


def save_market_config_document(root, document):
    """原子写入 conf/plugin_market.json 并保留 .webui-backup 备份。"""
    path = Path(root) / MARKET_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.with_name(path.name + '.webui-backup').write_bytes(path.read_bytes())
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            'w', encoding='utf-8', dir=path.parent, prefix='.plugin-market-', delete=False
        ) as output:
            temporary = Path(output.name)
            json.dump(document, output, ensure_ascii=False, indent=4)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def apply_market_env_overrides(document):
    effective = copy.deepcopy(document if document is not None else DEFAULT_MARKET_CONFIG)
    overrides = {}
    env_mode = (os.environ.get(ENV_DOWNLOAD_MODE) or '').strip().lower()
    if env_mode in ('frontend', 'backend'):
        effective['download_mode'] = env_mode
        overrides['download_mode'] = env_mode
    env_provider = (os.environ.get(ENV_PROVIDER_SOURCE_URL) or '').strip()
    if env_provider:
        try:
            validated_url = validate_https_url(env_provider)
        except MarketError:
            validated_url = ''
        if validated_url:
            overrides['provider_source_url'] = validated_url
            effective['sources'] = [
                {
                    'id': PROVIDER_SOURCE_ID,
                    'name': 'Provider Source',
                    'url': validated_url,
                    'fallback_urls': [],
                    'builtin': True,
                    'ephemeral': True,
                    'enabled': True,
                    'priority': 0,
                    'allow_private_network': False,
                    'allow_proxy_rewrite': False,
                },
                *effective['sources'],
            ]
    return effective, overrides


def rewrite_url_with_mirror(origin_url, mirror):
    mtype = mirror.get('type')
    if mtype == 'direct':
        return origin_url
    if mtype == 'prefix':
        base = mirror.get('base_url', '')
        if not base.endswith('/'):
            base += '/'
        return base + origin_url
    if mtype == 'template':
        template = mirror.get('template', '')
        return template.replace('{url_encoded}', quote(origin_url, safe='')).replace('{url}', origin_url)
    return origin_url


def sort_mirrors_by_rtt_and_priority(mirrors, probe_results=None):
    """按 RTT 分段（80ms 带宽内按 priority 升序）生成稳定全序。"""
    probes = probe_results or {}
    with_rtt = []
    without_rtt = []
    for mirror in mirrors:
        probe = probes.get(mirror['id'])
        rtt = probe.get('rtt_ms') if isinstance(probe, dict) and probe.get('ok') else None
        if isinstance(rtt, (int, float)) and not isinstance(rtt, bool) and rtt >= 0:
            with_rtt.append((float(rtt), mirror))
        else:
            without_rtt.append(mirror)

    with_rtt.sort(key=lambda pair: (pair[0], pair[1].get('priority', 100), pair[1]['id']))
    ordered = []
    band = []
    band_anchor = None
    for rtt, mirror in with_rtt:
        if band_anchor is None or rtt - band_anchor <= RTT_PRIORITY_BAND_MS:
            if band_anchor is None:
                band_anchor = rtt
            band.append((rtt, mirror))
        else:
            band.sort(key=lambda pair: (pair[1].get('priority', 100), pair[0], pair[1]['id']))
            ordered.extend(item[1] for item in band)
            band = [(rtt, mirror)]
            band_anchor = rtt
    if band:
        band.sort(key=lambda pair: (pair[1].get('priority', 100), pair[0], pair[1]['id']))
        ordered.extend(item[1] for item in band)

    without_rtt.sort(key=lambda item: (item.get('priority', 100), item['id']))
    ordered.extend(without_rtt)
    return ordered


def is_cors_blocked_for_frontend(url, mirror=None):
    host = (urlsplit(url).hostname or '').lower()
    if mirror is not None:
        hint = mirror.get('cors_hint', 'unknown')
        if hint == 'blocked':
            return True
        if hint == 'raw_only':
            return host != 'raw.githubusercontent.com'
        return False
    return host in ('github.com', 'www.github.com', 'objects.githubusercontent.com')


def _localize_builtin_source_name(source_id, name):
    if source_id == OFFICIAL_SOURCE_ID and name == 'OlivOS 官方插件源':
        return L10NAPI.t('OlivOS Official Plugin Source')
    return name


def _localize_builtin_mirror_fields(item):
    if not isinstance(item, dict):
        return item
    out = copy.deepcopy(item)
    if out.get('name') == 'GitHub 直连':
        out['name'] = L10NAPI.t('GitHub Direct')
    note = out.get('note')
    if note == '海外网络或本地已开启全局代理时推荐':
        out['note'] = L10NAPI.t('Recommended for overseas networks or when a global proxy is enabled')
    elif note == '公共加速节点，由客户端按 SHA-256 强制验签防篡改':
        out['note'] = L10NAPI.t('Public acceleration node; client enforces SHA-256 verification against tampering')
    elif note == '公共加速节点':
        out['note'] = L10NAPI.t('Public acceleration node')
    return out


def merge_mirrors_list(mirrors_doc, custom_mirrors):
    by_id = OrderedDict()
    for item in (mirrors_doc or {}).get('mirrors', BUILTIN_MIRRORS_DOC['mirrors']):
        if isinstance(item, dict) and isinstance(item.get('id'), str):
            by_id[item['id']] = _localize_builtin_mirror_fields(item)
    for item in custom_mirrors or []:
        if isinstance(item, dict) and isinstance(item.get('id'), str):
            by_id[item['id']] = copy.deepcopy(item)
    return list(by_id.values())


def _source_urls(source):
    return [source['url'], *(source.get('fallback_urls') or [])]


def _source_configured_origins(source):
    return {origin_of(url) for url in _source_urls(source) if origin_of(url)}


def normalize_mirrors_doc(raw):
    """校验并归一化 mirrors.json 文档，供后端抓取与前端 ingest 共用。"""
    if not isinstance(raw, dict) or raw.get('schema_version') != 1 or not isinstance(raw.get('mirrors'), list):
        return None
    mirrors = []
    for item in raw['mirrors']:
        try:
            mirrors.append(_validate_mirror_entry(item))
        except MarketError:
            continue
    if not mirrors:
        return None
    probe = raw.get('probe') if isinstance(raw.get('probe'), dict) else BUILTIN_MIRRORS_DOC['probe']
    expected = probe.get('expected_sha256', '').lower() if isinstance(probe.get('expected_sha256'), str) else ''
    return {
        'schema_version': 1,
        'updated_at': raw.get('updated_at') if isinstance(raw.get('updated_at'), str) else '',
        'probe': {
            'github_raw_target': (
                _safe_https_or_empty(probe.get('github_raw_target'))
                or BUILTIN_MIRRORS_DOC['probe']['github_raw_target']
            ),
            'github_release_target': (
                _safe_https_or_empty(probe.get('github_release_target'))
                or BUILTIN_MIRRORS_DOC['probe']['github_release_target']
            ),
            'expected_sha256': (
                expected if SHA256_RE.fullmatch(expected)
                else BUILTIN_MIRRORS_DOC['probe']['expected_sha256']
            ),
            'max_bytes': (
                probe['max_bytes']
                if type(probe.get('max_bytes')) is int and 64 <= probe['max_bytes'] <= 65536
                else 4096
            ),
            'timeout_ms': (
                probe['timeout_ms']
                if type(probe.get('timeout_ms')) is int and 500 <= probe['timeout_ms'] <= 30000
                else 4000
            ),
        },
        'mirrors': mirrors,
    }


def _is_proxy_candidate_url(origin_url, source, candidate_url, effective, mirrors_doc=None):
    if candidate_url == origin_url:
        return True
    if not source.get('allow_proxy_rewrite'):
        return False
    mirror_cfg = effective.get('mirror') or {}
    if (mirror_cfg.get('strategy') or 'auto') == 'direct':
        return False
    origin_host = (urlsplit(origin_url).hostname or '').lower()
    doc = mirrors_doc or BUILTIN_MIRRORS_DOC
    for mirror in merge_mirrors_list(doc, mirror_cfg.get('custom_mirrors')):
        if not mirror.get('enabled', True):
            continue
        applies_to = [h.lower() for h in mirror.get('applies_to', [])]
        if origin_host not in applies_to:
            continue
        if mirror.get('type') == 'direct':
            continue
        if rewrite_url_with_mirror(origin_url, mirror) == candidate_url:
            return True
    return False


def _build_source_entry(
    source,
    raw_index,
    *,
    origin_url='',
    candidate_url='',
    final_url='',
    mirrors_doc=None,
    previous_entry=None,
    etag='',
    last_modified='',
    mirror_id='',
    trusted_final_origin=False,
    index=None,
):
    source_id = source['id']
    allow_private = bool(source.get('allow_private_network', False))
    base_url = origin_url or candidate_url or source['url']
    candidate_url = candidate_url or base_url
    final_url = final_url or candidate_url
    if index is None:
        index = normalize_market_index(raw_index, fallback_source_id=source_id, fallback_name=source['name'])
    configured_origins = _source_configured_origins(source)
    allowed_origins = set(configured_origins)
    origin = origin_of(base_url)
    if origin:
        allowed_origins.add(origin)
    if candidate_url == base_url:
        final_origin = origin_of(final_url)
        if final_origin and (trusted_final_origin or final_origin in configured_origins):
            allowed_origins.add(final_origin)

    detail_urls = {}
    plugins_by_ns = {}
    for plugin in index['plugins']:
        plugins_by_ns[plugin['namespace']] = plugin
        d_url = plugin.get('detail_url', '')
        if d_url and origin_of(d_url) in allowed_origins:
            detail_urls[plugin['namespace']] = d_url

    bundle_detail_urls = {}
    bundles_by_id = {}
    for bundle in index.get('bundles') or []:
        bundles_by_id[bundle['bundle_id']] = bundle
        b_url = bundle.get('detail_url', '')
        if b_url and origin_of(b_url) in allowed_origins:
            bundle_detail_urls[bundle['bundle_id']] = b_url

    if (
        mirrors_doc is None
        and previous_entry
        and index.get('mirrors_url')
        and index['mirrors_url'] == (previous_entry.get('index') or {}).get('mirrors_url')
    ):
        mirrors_doc = previous_entry.get('mirrors_doc')

    now_iso = utc_now_iso()
    now_ts = time.time()
    ttl = index.get('ttl_seconds', DEFAULT_TTL_SECONDS)
    return {
        'source_id': source_id,
        'source_name': source['name'],
        'priority': source['priority'],
        'allow_private_network': allow_private,
        'allow_proxy_rewrite': bool(source.get('allow_proxy_rewrite')),
        'index': index,
        'plugins_by_ns': plugins_by_ns,
        'detail_urls': detail_urls,
        'bundles_by_id': bundles_by_id,
        'bundle_detail_urls': bundle_detail_urls,
        'allowed_origins': allowed_origins,
        'mirrors_doc': mirrors_doc,
        'etag': etag or '',
        'last_modified': last_modified or '',
        'origin_url': base_url,
        'candidate_url': candidate_url,
        'mirror_id': mirror_id or '',
        'fetched_at': now_iso,
        'fetched_at_ts': now_ts,
        'expires_at': time.monotonic() + ttl,
        'stale': False,
        'last_error': None,
        'used_url': final_url,
    }


def _source_failure_entry(source, error, cached=None):
    configured_origins = _source_configured_origins(source)
    if cached and cached.get('index') is not None:
        stale = cached.copy()
        stale.update({
            'source_name': source['name'],
            'priority': source['priority'],
            'allow_private_network': bool(source.get('allow_private_network', False)),
            'allow_proxy_rewrite': bool(source.get('allow_proxy_rewrite')),
            'stale': True,
            'last_error': error,
        })
        return stale
    return {
        'source_id': source['id'],
        'source_name': source['name'],
        'priority': source['priority'],
        'allow_private_network': bool(source.get('allow_private_network', False)),
        'allow_proxy_rewrite': bool(source.get('allow_proxy_rewrite')),
        'index': None,
        'plugins_by_ns': {},
        'detail_urls': {},
        'bundles_by_id': {},
        'bundle_detail_urls': {},
        'allowed_origins': configured_origins,
        'mirrors_doc': None,
        'etag': '',
        'last_modified': '',
        'origin_url': '',
        'candidate_url': '',
        'mirror_id': '',
        'fetched_at': '',
        'fetched_at_ts': 0,
        'expires_at': 0.0,
        'stale': False,
        'last_error': error,
        'used_url': '',
    }


def assemble_download_candidates(
    asset,
    *,
    mode='backend',
    mirror_config=None,
    mirrors_doc=None,
    probe_results=None,
    is_broken=None,
):
    """
    按设计文档 §4.5 组装下载候选：
    1. direct_urls 最优先
    2. allow_proxy_rewrite 时按 RTT(80ms 内按 priority) 排序的可用镜像改写 origin_url
    3. origin_url 兜底（前端模式跳过已知 CORS 阻塞直链；strategy=direct 不走任何镜像代理）
    """
    check_broken = is_broken or (lambda _key: False)
    mirror_cfg = mirror_config or {}
    strategy = mirror_cfg.get('strategy', 'auto')
    selected_id = (mirror_cfg.get('selected_id') or '').strip()
    origin_url = _safe_https_or_empty(asset.get('origin_url'))
    origin_host = (urlsplit(origin_url).hostname or '').lower() if origin_url else ''
    allow_rewrite = bool(asset.get('allow_proxy_rewrite'))

    candidates = []
    seen_urls = set()

    def push(url, mirror_id, breaker_key, kind):
        cleaned = _safe_https_or_empty(url)
        if not cleaned or cleaned in seen_urls or check_broken(breaker_key):
            return
        seen_urls.add(cleaned)
        candidates.append({
            'url': cleaned,
            'mirror_id': mirror_id,
            'breaker_key': breaker_key,
            'host': sanitize_url_host(cleaned),
            'kind': kind,
        })

    for direct_url in asset.get('direct_urls') or []:
        host = sanitize_url_host(direct_url)
        push(direct_url, f'direct:{host}', f'direct:{host}', 'direct_url')

    if not origin_url:
        return candidates

    if strategy == 'direct':
        push(origin_url, 'direct', 'mirror:direct', 'origin')
        return candidates

    all_mirrors = merge_mirrors_list(mirrors_doc, mirror_cfg.get('custom_mirrors'))
    applicable = []
    probes = probe_results or {}
    for mirror in all_mirrors:
        if not mirror.get('enabled', True):
            continue
        applies_to = [h.lower() for h in mirror.get('applies_to', [])]
        if origin_host not in applies_to:
            continue
        mtype = mirror.get('type')
        if mtype == 'direct':
            if mode == 'frontend' and is_cors_blocked_for_frontend(origin_url, mirror):
                continue
            probe_entry = probes.get(mirror['id'])
            if mode == 'backend' and isinstance(probe_entry, dict) and probe_entry.get('ok'):
                applicable.append(mirror)
            continue
        if not allow_rewrite:
            continue
        if mode == 'frontend' and is_cors_blocked_for_frontend(origin_url, mirror):
            continue
        applicable.append(mirror)

    sorted_mirrors = sort_mirrors_by_rtt_and_priority(applicable, probes)
    if strategy == 'manual' and selected_id:
        if selected_id == 'direct':
            if mode != 'frontend' or not is_cors_blocked_for_frontend(origin_url):
                push(origin_url, 'direct', 'mirror:direct', 'origin')
        else:
            chosen = [m for m in sorted_mirrors if m['id'] == selected_id]
            others = [m for m in sorted_mirrors if m['id'] != selected_id]
            sorted_mirrors = chosen + others

    for mirror in sorted_mirrors:
        mid = mirror['id']
        rewritten = rewrite_url_with_mirror(origin_url, mirror)
        push(rewritten, mid, f'mirror:{mid}', 'origin' if mirror.get('type') == 'direct' else 'mirror')

    if mode != 'frontend' or not is_cors_blocked_for_frontend(origin_url):
        push(origin_url, 'direct', 'mirror:direct', 'origin')

    return candidates


def _source_key(source):
    return (source['url'], tuple(source.get('fallback_urls') or ()), bool(source.get('allow_private_network')))


class MarketManager:
    def __init__(self, host):
        self.host = host
        self.lock = threading.RLock()
        self.source_caches = {}
        self.source_conditions = {}
        self.source_versions = {}
        self.inflight_sources = set()
        self.detail_caches = {}
        self.bundle_detail_caches = {}
        self.mirrors_doc = copy.deepcopy(BUILTIN_MIRRORS_DOC)
        self.probe_cache = {}
        self.probe_tested_at = ''
        self.probe_expires_at = 0.0
        self.circuit_breaker = {}
        self.tasks = OrderedDict()
        self.executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_DOWNLOADS, thread_name_prefix='olivos-market')
        self.closed = False
        self.clean_stale_part_files()

    def shutdown(self):
        with self.lock:
            self.closed = True
            active_tasks = list(self.tasks.values())
        for task in active_tasks:
            task['cancel_event'].set()
            resp = task.get('active_response')
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
        self.executor.shutdown(wait=False)

    @property
    def download_dir(self):
        return self.host.root / MARKET_DOWNLOAD_DIR

    def clean_stale_part_files(self):
        directory = self.download_dir
        if not directory.is_dir():
            return
        cutoff = time.time() - PART_RETENTION_SECONDS
        try:
            entries = list(directory.iterdir())
        except OSError:
            return
        for entry in entries:
            if not (entry.name.endswith('.part') or entry.name.endswith('.meta.json')):
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink(missing_ok=True)
            except OSError:
                continue

    def is_node_broken(self, key):
        with self.lock:
            until = self.circuit_breaker.get(key, 0.0)
            if until <= time.monotonic():
                self.circuit_breaker.pop(key, None)
                return False
            return True

    def trip_node(self, key):
        if not key:
            return
        with self.lock:
            self.circuit_breaker[key] = time.monotonic() + CIRCUIT_BREAKER_SECONDS

    def clear_node(self, key):
        if not key:
            return
        with self.lock:
            self.circuit_breaker.pop(key, None)

    def get_effective_config(self):
        document, error = load_market_config_document(self.host.root)
        revision = market_config_revision(document) if document is not None else None
        effective, overrides = apply_market_env_overrides(document)
        return document, effective, revision, overrides, error

    def _source_condition(self, source_id):
        with self.lock:
            cond = self.source_conditions.get(source_id)
            if cond is None:
                cond = threading.Condition(self.lock)
                self.source_conditions[source_id] = cond
            return cond

    def _fetch_mirrors_doc(self, session, mirrors_url, allowed_origins, allow_private, timeout):
        if not mirrors_url:
            return None
        try:
            resp, _ = request_with_redirects(
                session,
                'GET',
                mirrors_url,
                timeout=min(timeout, 15),
                allow_private_network=allow_private,
                allowed_origins=allowed_origins,
            )
            if resp.status_code != 200:
                resp.close()
                return None
            raw = json.loads(_read_bounded_bytes(resp, 1024 * 1024).decode('utf-8'))
            return normalize_mirrors_doc(raw)
        except Exception:
            return None

    def _active_probe_map(self):
        with self.lock:
            if time.monotonic() < self.probe_expires_at:
                return copy.deepcopy(self.probe_cache)
        return {}

    def _source_candidates(self, origin_url, source, effective):
        asset = {
            'origin_url': origin_url,
            'allow_proxy_rewrite': bool(source.get('allow_proxy_rewrite')),
            'direct_urls': [],
        }
        return assemble_download_candidates(
            asset,
            mode='backend',
            mirror_config=effective.get('mirror') or {},
            mirrors_doc=self._mirrors_for_config(effective),
            probe_results=self._active_probe_map(),
            is_broken=self.is_node_broken,
        )

    def _trip_candidate(self, candidate):
        if candidate.get('mirror_id') not in ('', 'direct'):
            self.trip_node(candidate.get('breaker_key', ''))

    def _clear_candidate(self, candidate):
        if candidate.get('mirror_id') not in ('', 'direct'):
            self.clear_node(candidate.get('breaker_key', ''))

    def _detail_candidates(self, detail_url, entry, effective):
        asset = {
            'origin_url': detail_url,
            'allow_proxy_rewrite': bool(entry.get('allow_proxy_rewrite')),
            'direct_urls': [],
        }
        return assemble_download_candidates(
            asset,
            mode='backend',
            mirror_config=effective.get('mirror') or {},
            mirrors_doc=self._mirrors_for_config(effective),
            probe_results=self._active_probe_map(),
            is_broken=self.is_node_broken,
        )

    def _fetch_detail_json(self, session, detail_url, entry, effective, *, allow_private, timeout, kind):
        candidates = self._detail_candidates(detail_url, entry, effective)
        errors = []
        last_kind = ''
        format_message = (
            L10NAPI.t('Market plugin detail format is invalid')
            if kind == 'plugin'
            else L10NAPI.t('Market bundle detail format is invalid')
        )
        allowed_origins = set(entry.get('allowed_origins') or ())

        for candidate in candidates:
            candidate_url = candidate['url']
            request_origins = set(allowed_origins)
            if candidate_url != detail_url:
                candidate_origin = origin_of(candidate_url)
                if candidate_origin:
                    request_origins.add(candidate_origin)
            try:
                resp, _ = request_with_redirects(
                    session,
                    'GET',
                    candidate_url,
                    headers={'Accept': 'application/json'},
                    timeout=timeout,
                    allow_private_network=allow_private,
                    allowed_origins=request_origins,
                )
            except requests.RequestException as exc:
                errors.append(str(exc))
                last_kind = 'network'
                self._trip_candidate(candidate)
                continue

            if resp.status_code != 200:
                code = resp.status_code
                resp.close()
                errors.append(f'HTTP {code}')
                last_kind = 'http'
                self._trip_candidate(candidate)
                continue

            try:
                body = _read_bounded_bytes(resp, MAX_DETAIL_BYTES)
            except requests.RequestException as exc:
                errors.append(str(exc))
                last_kind = 'network'
                self._trip_candidate(candidate)
                continue
            except MarketError:
                raise
            try:
                raw = json.loads(body.decode('utf-8'))
            except (ValueError, UnicodeDecodeError):
                raw = None
            invalid_json_text = L10NAPI.t('Invalid JSON')
            if not isinstance(raw, dict):
                errors.append(invalid_json_text)
                last_kind = 'format'
                self._trip_candidate(candidate)
                continue
            self._clear_candidate(candidate)
            return raw

        invalid_json_text = L10NAPI.t('Invalid JSON')
        if last_kind == 'format' and errors and all(item == invalid_json_text for item in errors):
            raise MarketUpstreamError(format_message)
        joined = '; '.join(errors) if errors else L10NAPI.t('Market source request failed')
        if kind == 'plugin':
            raise MarketUpstreamError(L10NAPI.t('Failed to fetch plugin detail: {0}', joined))
        raise MarketUpstreamError(L10NAPI.t('Failed to fetch bundle detail: {0}', joined))

    def _do_fetch_source(self, source, cached, network_conf, effective=None):
        source_id = source['id']
        allow_private = bool(source.get('allow_private_network', False))
        timeout = network_conf.get('timeout_seconds', 30)
        if effective is None:
            _, effective, _, _, _ = self.get_effective_config()
        urls = _source_urls(source)
        configured_origins = _source_configured_origins(source)
        url_errors = []
        seen_candidates = set()

        with create_http_session(network_conf) as session:
            for origin_url in urls:
                for candidate in self._source_candidates(origin_url, source, effective):
                    candidate_url = candidate['url']
                    mirror_id = candidate.get('mirror_id', '')
                    if candidate_url in seen_candidates:
                        continue
                    seen_candidates.add(candidate_url)
                    cond_headers = {'Accept': 'application/json'}
                    if cached and cached.get('index') is not None and cached.get('candidate_url') == candidate_url:
                        etag = cached.get('etag')
                        last_mod = cached.get('last_modified')
                        if etag:
                            cond_headers['If-None-Match'] = etag
                        if last_mod:
                            cond_headers['If-Modified-Since'] = last_mod
                    try:
                        resp, final_url = request_with_redirects(
                            session,
                            'GET',
                            candidate_url,
                            headers=cond_headers,
                            timeout=timeout,
                            allow_private_network=allow_private,
                        )
                    except (MarketError, requests.RequestException) as exc:
                        url_errors.append(f'{sanitize_url_host(candidate_url)}: {exc}')
                        self._trip_candidate(candidate)
                        continue

                    if (resp.status_code == 304 and cached and cached.get('candidate_url') == candidate_url
                            and cached.get('used_url') == final_url
                            and (cached.get('etag') or cached.get('last_modified'))):
                        resp.close()
                        self._clear_candidate(candidate)
                        now_iso = utc_now_iso()
                        now_ts = time.time()
                        ttl = cached['index'].get('ttl_seconds', DEFAULT_TTL_SECONDS)
                        updated = cached.copy()
                        updated.update(
                            source_name=source['name'],
                            priority=source['priority'],
                            allow_private_network=allow_private,
                            allow_proxy_rewrite=bool(source.get('allow_proxy_rewrite')),
                            fetched_at=now_iso,
                            fetched_at_ts=now_ts,
                            expires_at=time.monotonic() + ttl,
                            stale=False,
                            last_error=None,
                            used_url=final_url,
                            mirror_id=mirror_id,
                        )
                        return updated

                    if resp.status_code != 200:
                        status_code = resp.status_code
                        resp.close()
                        url_errors.append(f'{sanitize_url_host(candidate_url)}: HTTP {status_code}')
                        self._trip_candidate(candidate)
                        continue

                    etag = resp.headers.get('ETag', '').strip()
                    last_modified = resp.headers.get('Last-Modified', '').strip()
                    try:
                        body = _read_bounded_bytes(resp, MAX_INDEX_BYTES)
                        raw_json = json.loads(body.decode('utf-8'))
                        index = normalize_market_index(
                            raw_json, fallback_source_id=source_id, fallback_name=source['name']
                        )
                    except (ValueError, requests.RequestException) as exc:
                        url_errors.append(f'{sanitize_url_host(candidate_url)}: {exc}')
                        self._trip_candidate(candidate)
                        continue

                    mirrors_allowed = set(configured_origins)
                    origin = origin_of(origin_url)
                    if origin:
                        mirrors_allowed.add(origin)
                    mirrors_doc = None
                    if index.get('mirrors_url') and origin_of(index['mirrors_url']) in mirrors_allowed:
                        mirrors_doc = self._fetch_mirrors_doc(
                            session, index['mirrors_url'], mirrors_allowed, allow_private, timeout
                        )
                    self._clear_candidate(candidate)
                    return _build_source_entry(
                        source,
                        raw_json,
                        origin_url=origin_url,
                        candidate_url=candidate_url,
                        final_url=final_url,
                        mirrors_doc=mirrors_doc,
                        previous_entry=cached,
                        etag=etag,
                        last_modified=last_modified,
                        mirror_id=mirror_id,
                        trusted_final_origin=candidate_url == origin_url,
                        index=index,
                    )

        joined_error = '; '.join(url_errors) if url_errors else L10NAPI.t('Market source request failed')
        return _source_failure_entry(source, joined_error, cached=cached)

    def fetch_source(self, source, *, refresh=False, network_conf=None, effective=None):
        """对单个源执行带 TTL 与 single-flight 并发合并的索引获取。"""
        source_id = source['id']
        cond = self._source_condition(source_id)
        with cond:
            start_version = self.source_versions.get(source_id, 0)
            while source_id in self.inflight_sources:
                cond.wait()
            cached = self.source_caches.get(source_id)
            if cached and cached['source_key'] != _source_key(source):
                cached = None
            # 同一批等待者也共享失败结果，避免源离线时串行重试。
            refreshed_by_peer = self.source_versions.get(source_id, 0) > start_version
            if (
                cached is not None
                and (refreshed_by_peer or (
                    cached.get('index') is not None and not refresh and time.monotonic() < cached['expires_at']
                ))
            ):
                if (
                    cached.get('source_name') != source['name']
                    or cached.get('priority') != source['priority']
                    or cached.get('allow_private_network') != bool(source.get('allow_private_network', False))
                    or cached.get('allow_proxy_rewrite', False) != bool(source.get('allow_proxy_rewrite'))
                ):
                    cached = dict(
                        cached,
                        source_name=source['name'],
                        priority=source['priority'],
                        allow_private_network=bool(source.get('allow_private_network', False)),
                        allow_proxy_rewrite=bool(source.get('allow_proxy_rewrite')),
                    )
                    self.source_caches[source_id] = cached
                return cached
            self.inflight_sources.add(source_id)

        try:
            updated = self._do_fetch_source(source, cached, network_conf or {}, effective=effective)
            updated['source_key'] = _source_key(source)
            with self.lock:
                self.source_caches[source_id] = updated
                self.source_versions[source_id] = self.source_versions.get(source_id, 0) + 1
            return updated
        finally:
            with cond:
                self.inflight_sources.discard(source_id)
                cond.notify_all()

    def _ordered_enabled_sources(self, effective):
        enabled_sources = [
            (index, src)
            for index, src in enumerate(effective['sources'])
            if src.get('enabled', True)
        ]
        enabled_sources.sort(key=lambda pair: (pair[1].get('priority', 100), pair[0]))
        return [pair[1] for pair in enabled_sources]

    def _fresh_source_entry(self, source):
        desired_name = source['name']
        desired_priority = source['priority']
        desired_private = bool(source.get('allow_private_network', False))
        desired_proxy = bool(source.get('allow_proxy_rewrite'))
        with self.lock:
            entry = self.source_caches.get(source['id'])
            if (
                entry is not None
                and entry.get('index') is not None
                and entry.get('source_key') == _source_key(source)
                and not entry.get('stale')
                and time.monotonic() < entry.get('expires_at', 0.0)
            ):
                if (
                    entry.get('source_name') != desired_name
                    or entry.get('priority') != desired_priority
                    or entry.get('allow_private_network') != desired_private
                    or entry.get('allow_proxy_rewrite', False) != desired_proxy
                ):
                    entry = dict(
                        entry,
                        source_name=desired_name,
                        priority=desired_priority,
                        allow_private_network=desired_private,
                        allow_proxy_rewrite=desired_proxy,
                    )
                    self.source_caches[source['id']] = entry
                return entry
        return None

    def _store_source_entry(self, source, entry):
        entry['source_key'] = _source_key(source)
        with self.lock:
            self.source_caches[source['id']] = entry
            self.source_versions[source['id']] = self.source_versions.get(source['id'], 0) + 1

    def _compose_catalog(self, effective, ordered_sources, entries, overrides, config_error):
        if not ordered_sources:
            return {
                'ok': True,
                'schema_version': 1,
                'source_id': '',
                'name': L10NAPI.t('OlivOS Plugin Market'),
                'generated_at': '',
                'fetched_at': utc_now_iso(),
                'stale': False,
                'errors': [],
                'sources': [],
                'mirrors': self._effective_mirrors_payload(effective),
                'plugins': [],
                'bundles': [],
                'download_mode': effective['download_mode'],
                'overrides': overrides,
                'config_error': config_error,
            }

        any_usable = any(entry.get('index') is not None for entry in entries)
        errors = []
        source_summaries = []
        merged_plugins = OrderedDict()
        merged_bundles = OrderedDict()

        for src, entry in zip(ordered_sources, entries):
            index = entry.get('index')
            display_source_name = _localize_builtin_source_name(src['id'], src['name'])
            if entry.get('last_error'):
                errors.append({
                    'source_id': src['id'],
                    'source_name': display_source_name,
                    'error': entry['last_error'],
                    'stale': bool(entry.get('stale')),
                })
            source_summaries.append({
                'id': src['id'],
                'name': index['name'] if index else display_source_name,
                'configured_name': display_source_name,
                'priority': src['priority'],
                'builtin': bool(src.get('builtin')),
                'ephemeral': bool(src.get('ephemeral')),
                'ok': index is not None and not entry.get('stale'),
                'stale': bool(entry.get('stale')),
                'error': entry.get('last_error'),
                'generated_at': index.get('generated_at', '') if index else '',
                'fetched_at': entry.get('fetched_at', ''),
                'plugin_count': len(index['plugins']) if index else 0,
                'bundle_count': len(index.get('bundles') or []) if index else 0,
                'maintainer': index.get('maintainer', '') if index else '',
                'description': index.get('description', '') if index else '',
                'homepage': index.get('homepage', '') if index else '',
            })
            if index is None:
                continue
            for plugin in index['plugins']:
                ns = plugin['namespace']
                variant = {
                    'source_id': src['id'],
                    'source_name': display_source_name,
                    'priority': src['priority'],
                    'trust_tier': plugin['trust_tier'],
                    'status': plugin['status'],
                    'status_reason': plugin['status_reason'],
                    'detail_url': plugin['detail_url'],
                    'summary': plugin['summary'],
                    'author': plugin['author'],
                    'name': plugin['name'],
                    'category': plugin['category'],
                    'categories': plugin['categories'],
                    'tags': plugin['tags'],
                    'license': plugin['license'],
                    'icon_url': plugin['icon_url'],
                    'links': copy.deepcopy(plugin['links']),
                    'latest': copy.deepcopy(plugin['latest']),
                    'versions': copy.deepcopy(plugin['versions']),
                }
                if ns not in merged_plugins:
                    primary = copy.deepcopy(plugin)
                    primary['source_id'] = src['id']
                    primary['source_name'] = src['name']
                    primary['source_priority'] = src['priority']
                    primary['available_sources'] = [variant]
                    merged_plugins[ns] = primary
                else:
                    merged_plugins[ns]['available_sources'].append(variant)
            for bundle in index.get('bundles') or []:
                bid = bundle['bundle_id']
                b_variant = {
                    'source_id': src['id'],
                    'source_name': src['name'],
                    'priority': src['priority'],
                    'bundle_id': bid,
                    'name': bundle['name'],
                    'summary': bundle['summary'],
                    'tags': list(bundle['tags']),
                    'plugins': copy.deepcopy(bundle['plugins']),
                    'detail_url': bundle['detail_url'],
                }
                if bid not in merged_bundles:
                    primary_bundle = copy.deepcopy(bundle)
                    primary_bundle['source_id'] = src['id']
                    primary_bundle['source_name'] = src['name']
                    primary_bundle['source_priority'] = src['priority']
                    primary_bundle['available_sources'] = [b_variant]
                    merged_bundles[bid] = primary_bundle
                else:
                    merged_bundles[bid]['available_sources'].append(b_variant)

        if not any_usable:
            raise MarketUpstreamError(
                L10NAPI.t('Unable to load any enabled plugin market source'),
                errors=errors,
            )

        primary_entry = next(entry for entry in entries if entry.get('index') is not None)
        primary_index = primary_entry['index']
        latest_fetched = max((entry.get('fetched_at', '') for entry in entries if entry.get('fetched_at')), default='')

        return {
            'ok': True,
            'schema_version': 1,
            'source_id': primary_entry['source_id'],
            'name': primary_index.get('name') or primary_entry['source_name'],
            'generated_at': primary_index.get('generated_at', ''),
            'fetched_at': latest_fetched,
            'stale': any(bool(entry.get('stale')) for entry in entries if entry.get('index') is not None),
            'errors': errors,
            'sources': source_summaries,
            'mirrors': self._effective_mirrors_payload(effective),
            'plugins': list(merged_plugins.values()),
            'bundles': list(merged_bundles.values()),
            'download_mode': effective['download_mode'],
            'overrides': overrides,
            'config_error': config_error,
        }

    def get_catalog(self, *, refresh=False):
        _, effective, _, overrides, config_error = self.get_effective_config()
        ordered_sources = self._ordered_enabled_sources(effective)
        if not ordered_sources:
            return self._compose_catalog(effective, ordered_sources, [], overrides, config_error)

        net_conf = effective.get('backend_network', {})
        if len(ordered_sources) == 1:
            entries = [
                self.fetch_source(
                    ordered_sources[0], refresh=refresh, network_conf=net_conf, effective=effective
                )
            ]
        else:
            with ThreadPoolExecutor(max_workers=min(4, len(ordered_sources))) as pool:
                futures = [
                    pool.submit(
                        self.fetch_source,
                        src,
                        refresh=refresh,
                        network_conf=net_conf,
                        effective=effective,
                    )
                    for src in ordered_sources
                ]
                entries = [future.result() for future in futures]
        return self._compose_catalog(effective, ordered_sources, entries, overrides, config_error)

    def get_catalog_cache_state(self):
        _, effective, _, overrides, config_error = self.get_effective_config()
        ordered_sources = self._ordered_enabled_sources(effective)
        sources = []
        entries = []
        needs_fetch = []
        for src in ordered_sources:
            descriptor = {
                'id': src['id'],
                'name': src['name'],
                'url': src['url'],
                'fallback_urls': list(src.get('fallback_urls') or []),
                'priority': src['priority'],
                'builtin': bool(src.get('builtin')),
                'allow_proxy_rewrite': bool(src.get('allow_proxy_rewrite')),
            }
            if src.get('ephemeral'):
                descriptor['ephemeral'] = True
            sources.append(descriptor)
            entry = self._fresh_source_entry(src)
            if entry is None:
                needs_fetch.append(src['id'])
            else:
                entries.append(entry)
        fresh = not needs_fetch
        catalog = (
            self._compose_catalog(effective, ordered_sources, entries, overrides, config_error)
            if fresh else None
        )
        return {
            'ok': True,
            'fresh': fresh,
            'catalog': catalog,
            'sources': sources,
            'mirrors': self._effective_mirrors_payload(effective),
            'needs_fetch': needs_fetch,
        }

    def ingest_catalog(self, payload):
        if not isinstance(payload, dict):
            raise MarketError(L10NAPI.t('Market ingest payload must be an object'))
        raw_sources = payload.get('sources')
        if not isinstance(raw_sources, list):
            raise MarketError(L10NAPI.t('Market ingest sources must be a list'))
        _, effective, _, overrides, config_error = self.get_effective_config()
        ordered_sources = self._ordered_enabled_sources(effective)
        enabled_by_id = {src['id']: src for src in ordered_sources}
        mirrors_doc = self._mirrors_for_config(effective) or self.mirrors_doc
        updated_ids = set()

        for item in raw_sources[:200]:
            if not isinstance(item, dict):
                raise MarketError(L10NAPI.t('Market ingest source entry must be an object'))
            source_id = item.get('source_id')
            if not isinstance(source_id, str) or source_id not in enabled_by_id or source_id in updated_ids:
                continue
            updated_ids.add(source_id)
            src = enabled_by_id[source_id]
            with self.lock:
                cached = self.source_caches.get(source_id)
                if cached is not None and cached.get('source_key') != _source_key(src):
                    cached = None
            ok = item.get('ok')
            if not isinstance(ok, bool):
                raise MarketError(L10NAPI.t('Market ingest source ok must be a boolean'))
            if not ok:
                raw_error = item.get('error')
                error_text = (
                    raw_error.strip()[:1000]
                    if isinstance(raw_error, str) and raw_error.strip()
                    else L10NAPI.t('Market source request failed')
                )
                self._store_source_entry(src, _source_failure_entry(src, error_text, cached=cached))
                continue

            origin_url = item.get('origin_url')
            if not isinstance(origin_url, str) or origin_url not in _source_urls(src):
                raise MarketError(L10NAPI.t('Market source origin URL is not configured'))
            candidate_url = item.get('candidate_url') or origin_url
            if not isinstance(candidate_url, str):
                raise MarketError(L10NAPI.t('Market source candidate URL is invalid'))
            candidate_url = validate_https_url(candidate_url)
            if not _is_proxy_candidate_url(origin_url, src, candidate_url, effective, mirrors_doc=mirrors_doc):
                raise MarketSecurityError(L10NAPI.t('Market source candidate URL is outside the allowed mirror rules'))
            final_url = item.get('final_url') or candidate_url
            if not isinstance(final_url, str):
                raise MarketError(L10NAPI.t('Market source final URL is invalid'))
            final_url = validate_https_url(final_url)
            mirror_id = item.get('mirror_id') if isinstance(item.get('mirror_id'), str) else ''

            body = item.get('body')
            try:
                if not isinstance(body, dict):
                    raise MarketUpstreamError(L10NAPI.t('Market feed format is invalid'))
                encoded = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
                if len(encoded) > MAX_INDEX_BYTES:
                    raise MarketError(L10NAPI.t('Market response exceeded the size limit'))
                parsed_mirrors_doc = None
                raw_mirrors = item.get('mirrors_doc')
                if isinstance(raw_mirrors, dict) and raw_mirrors.get('ok', True):
                    mirrors_body = raw_mirrors.get('body')
                    if isinstance(mirrors_body, dict):
                        mirrors_encoded = json.dumps(
                            mirrors_body, ensure_ascii=False, separators=(',', ':')
                        ).encode('utf-8')
                        if len(mirrors_encoded) <= 1024 * 1024:
                            mirrors_origins = set(_source_configured_origins(src))
                            origin_origin = origin_of(origin_url)
                            if origin_origin:
                                mirrors_origins.add(origin_origin)
                            mirrors_url = _safe_https_or_empty(body.get('mirrors_url'))
                            if not mirrors_url or origin_of(mirrors_url) in mirrors_origins:
                                parsed_mirrors_doc = normalize_mirrors_doc(mirrors_body)
                entry = _build_source_entry(
                    src,
                    body,
                    origin_url=origin_url,
                    candidate_url=candidate_url,
                    final_url=final_url,
                    mirrors_doc=parsed_mirrors_doc,
                    previous_entry=cached,
                    mirror_id=mirror_id,
                    trusted_final_origin=False,
                )
            except (ValueError, MarketError) as exc:
                entry = _source_failure_entry(src, str(exc), cached=cached)
            self._store_source_entry(src, entry)

        entries = []
        for src in ordered_sources:
            entry = self.source_caches.get(src['id'])
            if src['id'] in updated_ids and entry is not None and entry.get('source_key') == _source_key(src):
                entries.append(entry)
                continue
            fresh = self._fresh_source_entry(src)
            if fresh is not None:
                entries.append(fresh)
                continue
            with self.lock:
                cached = self.source_caches.get(src['id'])
                if cached is not None and cached.get('source_key') != _source_key(src):
                    cached = None
            error_text = (cached or {}).get('last_error') or L10NAPI.t('Market source request failed')
            entries.append(_source_failure_entry(src, error_text, cached=cached))
        return self._compose_catalog(effective, ordered_sources, entries, overrides, config_error)

    def _mirrors_for_config(self, effective):
        # 按源优先级选择，不能由并发请求完成顺序决定。
        with self.lock:
            for src in sorted(effective['sources'], key=lambda item: item['priority']):
                entry = self.source_caches.get(src['id'])
                if (src['enabled'] and entry and entry['source_key'] == _source_key(src)
                        and entry.get('mirrors_doc')):
                    return entry['mirrors_doc']
            return self.mirrors_doc

    def _effective_mirrors_payload(self, effective_config):
        with self.lock:
            doc = self._mirrors_for_config(effective_config)
            probes = copy.deepcopy(self.probe_cache) if time.monotonic() < self.probe_expires_at else {}
            tested_at = self.probe_tested_at if probes else ''
        merged = merge_mirrors_list(doc, effective_config.get('mirror', {}).get('custom_mirrors'))
        for item in merged:
            probe = probes.get(item['id'])
            if probe:
                item['probe_result'] = probe
            item['circuit_broken'] = self.is_node_broken(f"mirror:{item['id']}")
        return {
            'schema_version': 1,
            'updated_at': doc.get('updated_at', ''),
            'probe': doc.get('probe', BUILTIN_MIRRORS_DOC['probe']),
            'mirrors': merged,
            'tested_at': tested_at,
        }

    def _resolve_cached_source_entry(self, namespace, source_id=None, *, allow_fetch=True):
        _, effective, _, _, _ = self.get_effective_config()
        enabled_sources = [
            (idx, src) for idx, src in enumerate(effective['sources']) if src.get('enabled', True)
        ]
        enabled_sources.sort(key=lambda pair: (pair[1].get('priority', 100), pair[0]))

        if allow_fetch:
            with self.lock:
                needs_catalog = not source_id and any(
                    self.source_caches.get(src['id'], {}).get('source_key') != _source_key(src)
                    for _, src in enabled_sources
                )
            if needs_catalog:
                self.get_catalog(refresh=False)

        catalog_incomplete = False
        with self.lock:
            if source_id:
                src_cfg = next((src for _, src in enabled_sources if src['id'] == source_id), None)
                entry = self.source_caches.get(source_id)
                if src_cfg is None:
                    raise MarketNotFoundError(
                        L10NAPI.t('Market source {0} does not exist or is disabled', source_id)
                    )
                if entry and (entry.get('index') is None or entry['source_key'] != _source_key(src_cfg)):
                    entry = None
            else:
                src_cfg = None
                entry = None
                for _, candidate_src in enabled_sources:
                    cand_entry = self.source_caches.get(candidate_src['id'])
                    if (
                        cand_entry is None
                        or cand_entry.get('index') is None
                        or cand_entry.get('source_key') != _source_key(candidate_src)
                    ):
                        catalog_incomplete = True
                        continue
                    if namespace in cand_entry['plugins_by_ns']:
                        src_cfg = candidate_src
                        entry = cand_entry
                        break

        if allow_fetch and source_id and entry is None and src_cfg is not None:
            entry = self.fetch_source(src_cfg, refresh=False, network_conf=effective.get('backend_network'))

        if entry is None or entry.get('index') is None:
            if not allow_fetch and (source_id or catalog_incomplete):
                raise MarketNotFoundError(
                    L10NAPI.t('Market catalog is not cached; refresh the market catalog first')
                )
            raise MarketNotFoundError(L10NAPI.t('Plugin {0} was not found in the market catalog', namespace))
        plugin = (entry.get('plugins_by_ns') or {}).get(namespace)
        if plugin is None:
            raise MarketNotFoundError(L10NAPI.t('Plugin {0} was not found in the selected market source', namespace))
        return effective, src_cfg, entry, plugin

    def get_detail(self, namespace, source_id=None, *, refresh=False):
        if not isinstance(namespace, str) or not namespace.strip() or not NAMESPACE_RE.fullmatch(namespace.strip()):
            raise MarketError(L10NAPI.t('Invalid plugin namespace'))
        namespace = namespace.strip()
        if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
            raise MarketError(L10NAPI.t('Invalid market source id'))

        effective, src_cfg, entry, plugin = self._resolve_cached_source_entry(namespace, source_id)
        resolved_source_id = entry['source_id']
        detail_url = (entry.get('detail_urls') or {}).get(namespace)
        raw_detail_url = plugin.get('detail_url', '')
        if not raw_detail_url:
            raise MarketError(L10NAPI.t('Plugin {0} does not declare a valid detail_url', namespace))
        if not detail_url or detail_url != raw_detail_url:
            raise MarketSecurityError(L10NAPI.t('Market detail URL is outside the allowed source origin'))

        cache_key = (resolved_source_id, namespace)
        with self.lock:
            cached_detail = self.detail_caches.get(cache_key)
        if (
            not refresh
            and cached_detail is not None
            and cached_detail['plugin'] is plugin
            and cached_detail['data']['source_name'] == entry['source_name']
            and time.monotonic() < cached_detail.get('expires_at', 0.0)
        ):
            return cached_detail['data']

        net_conf = effective.get('backend_network', {})
        allow_private = (
            bool(src_cfg.get('allow_private_network', False))
            if src_cfg
            else bool(entry.get('allow_private_network'))
        )
        summary_with_source = dict(plugin, source_id=resolved_source_id, source_name=entry['source_name'])

        with create_http_session(net_conf) as session:
            raw_detail = self._fetch_detail_json(
                session,
                detail_url,
                entry,
                effective,
                allow_private=allow_private,
                timeout=net_conf.get('timeout_seconds', 30),
                kind='plugin',
            )

        normalized = normalize_plugin_detail(raw_detail, summary_with_source)
        ttl = entry['index'].get('ttl_seconds', DEFAULT_TTL_SECONDS)
        with self.lock:
            self.detail_caches[cache_key] = {
                'plugin': plugin,
                'expires_at': time.monotonic() + max(60, ttl),
                'data': normalized,
            }
        return normalized

    def _validate_ingested_detail_final_url(self, effective, entry, detail_url, payload):
        candidate_url = payload.get('candidate_url')
        if candidate_url not in (None, ''):
            candidate_url = validate_https_url(candidate_url)
            src_like = {'allow_proxy_rewrite': bool(entry.get('allow_proxy_rewrite'))}
            if candidate_url != detail_url and not _is_proxy_candidate_url(
                detail_url,
                src_like,
                candidate_url,
                effective,
                mirrors_doc=self._mirrors_for_config(effective),
            ):
                raise MarketSecurityError(L10NAPI.t('Market detail URL is outside the allowed source origin'))
        else:
            candidate_url = ''
        final_url = payload.get('final_url')
        if final_url in (None, ''):
            final_url = detail_url
        if not isinstance(final_url, str):
            raise MarketError(L10NAPI.t('Market source final URL is invalid'))
        final_url = validate_https_url(final_url)
        allowed_origins = set(entry.get('allowed_origins') or ())
        if origin_of(final_url) in allowed_origins:
            return final_url
        if candidate_url and final_url == candidate_url:
            return final_url
        src_like = {'allow_proxy_rewrite': bool(entry.get('allow_proxy_rewrite'))}
        if _is_proxy_candidate_url(
            detail_url,
            src_like,
            final_url,
            effective,
            mirrors_doc=self._mirrors_for_config(effective),
        ):
            return final_url
        raise MarketSecurityError(L10NAPI.t('Market detail URL is outside the allowed source origin'))

    def ingest_detail(self, payload):
        if not isinstance(payload, dict):
            raise MarketError(L10NAPI.t('Market ingest payload must be an object'))
        namespace = payload.get('namespace')
        if not isinstance(namespace, str) or not namespace.strip() or not NAMESPACE_RE.fullmatch(namespace.strip()):
            raise MarketError(L10NAPI.t('Invalid plugin namespace'))
        namespace = namespace.strip()
        source_id = payload.get('source_id') or None
        if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
            raise MarketError(L10NAPI.t('Invalid market source id'))
        raw_body = payload.get('body')
        if not isinstance(raw_body, dict):
            raise MarketUpstreamError(L10NAPI.t('Market plugin detail format is invalid'))

        effective, _, entry, plugin = self._resolve_cached_source_entry(
            namespace, source_id, allow_fetch=False
        )
        resolved_source_id = entry['source_id']
        detail_url = (entry.get('detail_urls') or {}).get(namespace)
        raw_detail_url = plugin.get('detail_url', '')
        if not raw_detail_url:
            raise MarketError(L10NAPI.t('Plugin {0} does not declare a valid detail_url', namespace))
        if not detail_url or detail_url != raw_detail_url:
            raise MarketSecurityError(L10NAPI.t('Market detail URL is outside the allowed source origin'))
        self._validate_ingested_detail_final_url(effective, entry, detail_url, payload)

        summary_with_source = dict(plugin, source_id=resolved_source_id, source_name=entry['source_name'])
        normalized = normalize_plugin_detail(raw_body, summary_with_source)
        ttl = entry['index'].get('ttl_seconds', DEFAULT_TTL_SECONDS)
        with self.lock:
            self.detail_caches[(resolved_source_id, namespace)] = {
                'plugin': plugin,
                'expires_at': time.monotonic() + max(60, ttl),
                'data': normalized,
            }
        return normalized

    def _resolve_cached_bundle_source_entry(self, bundle_id, source_id=None, *, allow_fetch=True):
        _, effective, _, _, _ = self.get_effective_config()
        enabled_sources = [
            (idx, src) for idx, src in enumerate(effective['sources']) if src.get('enabled', True)
        ]
        enabled_sources.sort(key=lambda pair: (pair[1].get('priority', 100), pair[0]))

        if allow_fetch:
            with self.lock:
                needs_catalog = not source_id and any(
                    self.source_caches.get(src['id'], {}).get('source_key') != _source_key(src)
                    for _, src in enabled_sources
                )
            if needs_catalog:
                self.get_catalog(refresh=False)

        def _lookup_unlocked():
            now = time.monotonic()
            if source_id:
                found_cfg = next((src for _, src in enabled_sources if src['id'] == source_id), None)
                found_entry = self.source_caches.get(source_id)
                if found_cfg is None:
                    raise MarketNotFoundError(
                        L10NAPI.t('Market source {0} does not exist or is disabled', source_id)
                    )
                if found_entry and (
                    found_entry.get('index') is None
                    or found_entry['source_key'] != _source_key(found_cfg)
                    or now >= found_entry.get('expires_at', 0.0)
                ):
                    found_entry = None
                return found_cfg, found_entry, False

            found_cfg = None
            found_entry = None
            has_expired = False
            for _, candidate_src in enabled_sources:
                cand_entry = self.source_caches.get(candidate_src['id'])
                if not cand_entry or cand_entry['source_key'] != _source_key(candidate_src):
                    has_expired = True
                    continue
                if now >= cand_entry.get('expires_at', 0.0):
                    has_expired = True
                if found_entry is None and bundle_id in (cand_entry.get('bundles_by_id') or {}):
                    found_cfg = candidate_src
                    found_entry = cand_entry
            needs_refresh = has_expired and (
                found_entry is None or now >= found_entry.get('expires_at', 0.0)
            )
            return found_cfg, found_entry, needs_refresh

        with self.lock:
            src_cfg, entry, needs_refresh = _lookup_unlocked()

        if allow_fetch and not source_id and needs_refresh and enabled_sources:
            self.get_catalog(refresh=False)
            with self.lock:
                src_cfg, entry, _ = _lookup_unlocked()

        if allow_fetch and source_id and entry is None and src_cfg is not None:
            entry = self.fetch_source(src_cfg, refresh=False, network_conf=effective.get('backend_network'))

        if entry is None or entry.get('index') is None:
            if allow_fetch and source_id and entry is not None and entry.get('last_error'):
                raise MarketUpstreamError(
                    L10NAPI.t('Failed to fetch bundle detail: {0}', entry['last_error'])
                )
            if not allow_fetch:
                if source_id:
                    raise MarketNotFoundError(
                        L10NAPI.t('Market catalog is not cached; refresh the market catalog first')
                    )
                with self.lock:
                    catalog_incomplete = any(
                        (self.source_caches.get(src['id']) or {}).get('index') is None
                        or (self.source_caches.get(src['id']) or {}).get('source_key') != _source_key(src)
                        for _, src in enabled_sources
                    )
                if catalog_incomplete:
                    raise MarketNotFoundError(
                        L10NAPI.t('Market catalog is not cached; refresh the market catalog first')
                    )
            raise MarketNotFoundError(L10NAPI.t('Bundle {0} was not found in the market catalog', bundle_id))
        bundle = (entry.get('bundles_by_id') or {}).get(bundle_id)
        if bundle is None:
            raise MarketNotFoundError(
                L10NAPI.t('Bundle {0} was not found in the selected market source', bundle_id)
            )
        return effective, src_cfg, entry, bundle

    def get_bundle_detail(self, bundle_id, source_id=None, refresh=False):
        if not isinstance(bundle_id, str) or not bundle_id.strip() or not BUNDLE_ID_RE.fullmatch(bundle_id.strip()):
            raise MarketError(L10NAPI.t('Invalid market bundle id'))
        bundle_id = bundle_id.strip()
        if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
            raise MarketError(L10NAPI.t('Invalid market source id'))

        effective, src_cfg, entry, bundle = self._resolve_cached_bundle_source_entry(bundle_id, source_id)
        resolved_source_id = entry['source_id']
        detail_url = (entry.get('bundle_detail_urls') or {}).get(bundle_id)
        raw_detail_url = bundle.get('detail_url', '')
        if not raw_detail_url:
            raise MarketError(L10NAPI.t('Bundle {0} does not declare a valid detail_url', bundle_id))
        if not detail_url or detail_url != raw_detail_url:
            raise MarketSecurityError(L10NAPI.t('Market detail URL is outside the allowed source origin'))

        cache_key = (resolved_source_id, bundle_id)
        with self.lock:
            cached_detail = self.bundle_detail_caches.get(cache_key)
        if (
            not refresh
            and cached_detail is not None
            and cached_detail['bundle'] is bundle
            and cached_detail['data']['source_name'] == entry['source_name']
            and time.monotonic() < cached_detail.get('expires_at', 0.0)
        ):
            return cached_detail['data']

        net_conf = effective.get('backend_network', {})
        allow_private = (
            bool(src_cfg.get('allow_private_network', False))
            if src_cfg
            else bool(entry.get('allow_private_network'))
        )
        summary_with_source = dict(bundle, source_id=resolved_source_id, source_name=entry['source_name'])

        with create_http_session(net_conf) as session:
            raw_detail = self._fetch_detail_json(
                session,
                detail_url,
                entry,
                effective,
                allow_private=allow_private,
                timeout=net_conf.get('timeout_seconds', 30),
                kind='bundle',
            )

        normalized = normalize_bundle_detail(raw_detail, summary_with_source)
        ttl = entry['index'].get('ttl_seconds', DEFAULT_TTL_SECONDS)
        with self.lock:
            self.bundle_detail_caches[cache_key] = {
                'bundle': bundle,
                'expires_at': time.monotonic() + max(60, ttl),
                'data': normalized,
            }
        return normalized

    def ingest_bundle_detail(self, payload):
        if not isinstance(payload, dict):
            raise MarketError(L10NAPI.t('Market ingest payload must be an object'))
        bundle_id = payload.get('bundle_id')
        if not isinstance(bundle_id, str) or not bundle_id.strip() or not BUNDLE_ID_RE.fullmatch(bundle_id.strip()):
            raise MarketError(L10NAPI.t('Invalid market bundle id'))
        bundle_id = bundle_id.strip()
        source_id = payload.get('source_id') or None
        if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
            raise MarketError(L10NAPI.t('Invalid market source id'))
        raw_body = payload.get('body')
        if not isinstance(raw_body, dict):
            raise MarketUpstreamError(L10NAPI.t('Market bundle detail format is invalid'))

        effective, _, entry, bundle = self._resolve_cached_bundle_source_entry(
            bundle_id, source_id, allow_fetch=False
        )
        resolved_source_id = entry['source_id']
        detail_url = (entry.get('bundle_detail_urls') or {}).get(bundle_id)
        raw_detail_url = bundle.get('detail_url', '')
        if not raw_detail_url:
            raise MarketError(L10NAPI.t('Bundle {0} does not declare a valid detail_url', bundle_id))
        if not detail_url or detail_url != raw_detail_url:
            raise MarketSecurityError(L10NAPI.t('Market detail URL is outside the allowed source origin'))
        self._validate_ingested_detail_final_url(effective, entry, detail_url, payload)

        summary_with_source = dict(bundle, source_id=resolved_source_id, source_name=entry['source_name'])
        normalized = normalize_bundle_detail(raw_body, summary_with_source)
        ttl = entry['index'].get('ttl_seconds', DEFAULT_TTL_SECONDS)
        with self.lock:
            self.bundle_detail_caches[(resolved_source_id, bundle_id)] = {
                'bundle': bundle,
                'expires_at': time.monotonic() + max(60, ttl),
                'data': normalized,
            }
        return normalized

    def get_runtime_snapshot(self):
        with self.host.plugin_fs_lock:
            files, _ = pluginFileAPI._scan(self.host)
            staged_count = len(self.host.plugin_stage.active())
        with self.host.lock:
            loaded_plugins = copy.deepcopy(self.host.plugins)

        installed = {}
        for src_item in files['source_plugins']:
            ns = src_item.get('namespace')
            if not ns or src_item.get('parse_error'):
                continue
            installed[ns] = {
                'namespace': ns,
                'name': src_item.get('name', ns),
                'version': str(src_item.get('version', '0')),
                'svn': src_item.get('svn', 0) if type(src_item.get('svn')) is int else 0,
                'is_source': True,
                'source_path': src_item.get('path', ''),
                'opk_paths': [],
                'parent_dir': src_item.get('parent_dir', ''),
                'loaded': bool(src_item.get('loaded') or ns in loaded_plugins),
            }
        for opk_item in files['opks']:
            ns = opk_item.get('namespace')
            if not ns or opk_item.get('parse_error'):
                continue
            svn_val = opk_item.get('svn', 0) if type(opk_item.get('svn')) is int else 0
            existing = installed.get(ns)
            if existing is None:
                installed[ns] = {
                    'namespace': ns,
                    'name': opk_item.get('name', ns),
                    'version': str(opk_item.get('version', '0')),
                    'svn': svn_val,
                    'is_source': False,
                    'source_path': None,
                    'opk_paths': [opk_item['path']],
                    'parent_dir': opk_item.get('parent_dir', ''),
                    'loaded': bool(opk_item.get('loaded') or ns in loaded_plugins),
                }
            else:
                if opk_item['path'] not in existing['opk_paths']:
                    existing['opk_paths'].append(opk_item['path'])
                if not existing['is_source'] and (
                    opk_item['loaded'] or (not existing['loaded'] and svn_val > existing['svn'])
                ):
                    existing['name'] = opk_item.get('name', ns)
                    existing['svn'] = svn_val
                    existing['version'] = str(opk_item.get('version', existing['version']))
                    existing['parent_dir'] = opk_item.get('parent_dir', existing['parent_dir'])
                existing['loaded'] = existing['loaded'] or bool(opk_item.get('loaded'))

        return {
            'ok': True,
            'olivos_version': infoAPI.OlivOS_Version_Short,
            'olivos_full_version': infoAPI.OlivOS_Version,
            'olivos_svn': infoAPI.OlivOS_SVN,
            'compatible_svn': infoAPI.OlivOS_SVN_Compatible,
            'old_compatible_svn': infoAPI.OlivOS_SVN_OldCompatible,
            'files_revision': files['revision'],
            'reload_required': files['reload_required'],
            'folders': files['folders'],
            'installed': installed,
            'staged_count': staged_count,
        }

    def probe_mirrors(self, *, timeout_ms=None, max_bytes=None):
        _, effective, _, _, _ = self.get_effective_config()
        doc = self._mirrors_for_config(effective)
        probe_cfg = doc.get('probe', BUILTIN_MIRRORS_DOC['probe'])
        eff_timeout_ms = probe_cfg.get('timeout_ms', 4000) if timeout_ms is None else timeout_ms
        eff_max_bytes = probe_cfg.get('max_bytes', 4096) if max_bytes is None else max_bytes
        if type(eff_timeout_ms) is not int or not 500 <= eff_timeout_ms <= 30000:
            raise MarketError(L10NAPI.t('Probe timeout_ms must be between 500 and 30000'))
        if type(eff_max_bytes) is not int or not 64 <= eff_max_bytes <= 65536:
            raise MarketError(L10NAPI.t('Probe max_bytes must be between 64 and 65536'))

        target_url = probe_cfg.get('github_raw_target') or probe_cfg.get('github_release_target')
        expected_sha = probe_cfg.get('expected_sha256', '')
        mirrors = [
            m for m in merge_mirrors_list(doc, effective.get('mirror', {}).get('custom_mirrors'))
            if m.get('enabled', True)
        ]
        net_conf = effective.get('backend_network', {})
        tested_at = utc_now_iso()

        def probe_one(mirror):
            probe_url = rewrite_url_with_mirror(target_url, mirror)
            started = time.perf_counter()
            try:
                with create_http_session(net_conf) as session:
                    resp, _ = request_with_redirects(
                        session,
                        'GET',
                        probe_url,
                        timeout=eff_timeout_ms / 1000.0,
                        stream=True,
                        allow_private_network=False,
                    )
                    if resp.status_code not in (200, 206):
                        code = resp.status_code
                        resp.close()
                        return {
                            'id': mirror['id'],
                            'name': mirror['name'],
                            'ok': False,
                            'rtt_ms': None,
                            'error': f'HTTP {code}',
                            'tested_at': tested_at,
                        }
                    data = _read_bounded_bytes(resp, eff_max_bytes)
                rtt_ms = round((time.perf_counter() - started) * 1000.0, 1)
                if expected_sha and hashlib.sha256(data).hexdigest() != expected_sha:
                    return {
                        'id': mirror['id'],
                        'name': mirror['name'],
                        'ok': False,
                        'rtt_ms': None,
                        'error': 'SHA-256 mismatch',
                        'tested_at': tested_at,
                    }
                self.clear_node(f"mirror:{mirror['id']}")
                return {
                    'id': mirror['id'],
                    'name': mirror['name'],
                    'ok': True,
                    'rtt_ms': rtt_ms,
                    'error': None,
                    'tested_at': tested_at,
                }
            except Exception as exc:
                return {
                    'id': mirror['id'],
                    'name': mirror['name'],
                    'ok': False,
                    'rtt_ms': None,
                    'error': str(exc),
                    'tested_at': tested_at,
                }

        results = []
        if mirrors:
            with ThreadPoolExecutor(max_workers=min(6, len(mirrors))) as pool:
                futures = [pool.submit(probe_one, m) for m in mirrors]
                results = [f.result() for f in futures]

        cache_map = {item['id']: item for item in results}
        with self.lock:
            self.probe_cache = cache_map
            self.probe_tested_at = tested_at
            self.probe_expires_at = time.monotonic() + PROBE_CACHE_SECONDS

        healthy_mirrors = [m for m in mirrors if cache_map.get(m['id'], {}).get('ok')]
        ranked = sort_mirrors_by_rtt_and_priority(healthy_mirrors, cache_map)
        return {
            'ok': True,
            'tested_at': tested_at,
            'recommended_id': ranked[0]['id'] if ranked else None,
            'results': results,
        }

    def _resolve_install_spec(self, item_req):
        if not isinstance(item_req, dict):
            raise MarketError(L10NAPI.t('Market install item must be an object'))
        namespace = item_req.get('namespace')
        if not isinstance(namespace, str) or not NAMESPACE_RE.fullmatch(namespace.strip()):
            raise MarketError(L10NAPI.t('Invalid plugin namespace'))
        namespace = namespace.strip()
        source_id = item_req.get('source_id')
        if source_id is not None and (not isinstance(source_id, str) or not SOURCE_ID_RE.fullmatch(source_id)):
            raise MarketError(L10NAPI.t('Invalid market source id'))

        effective, src_cfg, entry, plugin = self._resolve_cached_source_entry(namespace, source_id)
        resolved_source_id = entry['source_id']
        if plugin.get('status') == 'blocked':
            raise MarketSecurityError(
                L10NAPI.t('Plugin {0} is blocked by the market for security reasons and cannot be installed', namespace)
            )

        requested_tag = item_req.get('tag')
        if requested_tag is not None and (not isinstance(requested_tag, str) or not requested_tag.strip()):
            raise MarketError(L10NAPI.t('Invalid release tag'))
        requested_tag = requested_tag.strip() if isinstance(requested_tag, str) else ''

        chosen = None
        if not requested_tag or requested_tag == plugin['latest'].get('tag'):
            chosen = plugin['latest']
            dependencies = plugin['latest']['dependencies']
        else:
            for ver in plugin.get('versions') or []:
                if ver.get('tag') == requested_tag:
                    chosen = ver
                    break
            if chosen is None and (entry.get('detail_urls') or {}).get(namespace):
                detail = self.get_detail(namespace, resolved_source_id)
                for ver in detail.get('versions') or []:
                    if ver.get('tag') == requested_tag:
                        chosen = ver
                        break
            if chosen is None:
                raise MarketNotFoundError(
                    L10NAPI.t(
                        'Release tag {0} for plugin {1} was not found in the market source',
                        requested_tag,
                        namespace,
                    )
                )
            dependencies = chosen.get('dependencies') or plugin['latest']['dependencies']

        asset = chosen.get('asset') or {}
        has_asset_url = bool(asset.get('origin_url') or asset.get('direct_urls'))
        if not asset.get('sha256') or asset.get('size', 0) <= 0 or not has_asset_url:
            raise MarketError(L10NAPI.t('Market plugin {0} does not have a valid downloadable asset', namespace))
        if asset['size'] > pluginFileAPI.MAX_STAGE_FILE_BYTES:
            raise MarketError(L10NAPI.t('The uploaded file exceeds the per-file or total staging limit'))

        client_sha = item_req.get('sha256')
        if client_sha is not None and (not isinstance(client_sha, str) or client_sha.lower() != asset['sha256']):
            raise MarketSecurityError(L10NAPI.t('Requested asset SHA-256 does not match the market catalog'))
        client_size = item_req.get('size')
        if client_size is not None and (type(client_size) is not int or client_size != asset['size']):
            raise MarketSecurityError(L10NAPI.t('Requested asset size does not match the market catalog'))

        target_dir = item_req.get('target_dir')
        if target_dir is None:
            target_dir = effective.get('default_target_dir', '')
        if not isinstance(target_dir, str):
            raise MarketError(L10NAPI.t('target_dir must be a string'))
        target_dir = _validate_target_dir_value(target_dir)

        allow_private = (
            bool(src_cfg.get('allow_private_network', False))
            if src_cfg
            else bool(entry.get('allow_private_network'))
        )
        market_meta = {
            'schema_version': 1,
            'source_id': resolved_source_id,
            'source_name': entry['source_name'],
            'namespace': namespace,
            'name': plugin['name'],
            'version': chosen['version'],
            'svn': chosen['svn'] if type(chosen.get('svn')) is int else 0,
            'tag': chosen['tag'],
            'channel': chosen.get('channel', 'stable'),
            'sha256': asset['sha256'],
            'size': asset['size'],
            'asset_name': asset['filename'] or f'{namespace}.opk',
            'min_olivos_svn': chosen.get('min_olivos_svn', plugin['latest'].get('min_olivos_svn', 0)),
            'max_olivos_svn': chosen.get('max_olivos_svn', plugin['latest'].get('max_olivos_svn')),
            'compatible_svn': chosen.get('compatible_svn', plugin['latest'].get('compatible_svn')),
            'dependencies': copy.deepcopy(dependencies),
            'has_binaries': bool(plugin['latest']['audit']['has_binaries']),
        }

        return {
            'source_id': resolved_source_id,
            'source_name': entry['source_name'],
            'allow_private_network': allow_private,
            'namespace': namespace,
            'name': plugin['name'],
            'version': market_meta['version'],
            'svn': market_meta['svn'],
            'tag': market_meta['tag'],
            'target_dir': target_dir,
            'asset': copy.deepcopy(asset),
            'market_meta': market_meta,
            'effective_config': effective,
        }

    def _task_public_dict(self, task):
        return {
            'task_id': task['task_id'],
            'source_id': task['source_id'],
            'source_name': task['source_name'],
            'namespace': task['namespace'],
            'name': task['name'],
            'tag': task['tag'],
            'version': task['version'],
            'svn': task['svn'],
            'target_dir': task['target_dir'],
            'status': task['status'],
            'downloaded': task['downloaded'],
            'total': task['total'],
            'percent': task['percent'],
            'speed_bps': task['speed_bps'],
            'mirror_id': task['mirror_id'],
            'resumed_from': task['resumed_from'],
            'upload_id': task['upload_id'],
            'stage_summary': task['stage_summary'],
            'error': task['error'],
            'cancelled': task['cancelled'],
            'attempts': list(task['attempts']),
            'created_at': task['created_at'],
            'updated_at': task['updated_at'],
        }

    def list_tasks(self):
        with self.lock:
            return [self._task_public_dict(task) for task in self.tasks.values()]

    def _find_matching_staged_item(self, spec):
        """在已暂存草稿中查找与当前安装规格完全一致的有效条目（调用前须持有 plugin_fs_lock）。"""
        expected_sha = spec['asset']['sha256']
        expected_name = spec['market_meta']['asset_name']
        expected_dir = spec['target_dir']
        normalized_meta = pluginFileAPI.validate_market_meta(spec['market_meta'], require_market=True)
        for existing in self.host.plugin_stage.active().values():
            existing_summary = existing.get('summary') or {}
            if (
                existing.get('sha256') == expected_sha
                and existing_summary.get('filename') == expected_name
                and existing_summary.get('target_dir') == expected_dir
                and existing_summary.get('source') == 'market'
                and existing_summary.get('market_meta') == normalized_meta
            ):
                return existing
        return None

    def enqueue_install(self, body):
        if not isinstance(body, dict):
            raise MarketError(L10NAPI.t('Market install request must be a JSON object'))
        if 'items' in body:
            raw_items = body['items']
            if not isinstance(raw_items, list) or not raw_items or len(raw_items) > 32:
                raise MarketError(L10NAPI.t('Market install items must be a list of 1 to 32 entries'))
        else:
            raw_items = [body]

        specs = [self._resolve_install_spec(item) for item in raw_items]
        created = []
        new_tasks = []
        now_iso = utc_now_iso()
        with self.host.plugin_fs_lock:
            self.host.plugin_stage.expire()
            matched_staged = [self._find_matching_staged_item(spec) for spec in specs]
            scanned_files = None
            if any(item is not None for item in matched_staged):
                scanned_files, _ = pluginFileAPI._scan(self.host)
            with self.lock:
                if self.closed:
                    raise MarketError(L10NAPI.t('Plugin market downloader is shutting down'))
                protected_upload_ids = {item['upload_id'] for item in matched_staged if item is not None}
                protected_task_ids = {
                    tid for tid, task in self.tasks.items()
                    if task['status'] == 'done' and task.get('upload_id') in protected_upload_ids
                }
                new_needed = 0
                for spec, staged in zip(specs, matched_staged):
                    if staged is not None:
                        existing_done = next(
                            (
                                task for task in self.tasks.values()
                                if task['status'] == 'done'
                                and task.get('upload_id') == staged['upload_id']
                                and task['namespace'] == spec['namespace']
                                and task['tag'] == spec['tag']
                                and task['source_id'] == spec['source_id']
                            ),
                            None,
                        )
                        if existing_done is None:
                            new_needed += 1
                    else:
                        new_needed += 1
                excess = len(self.tasks) + new_needed - MAX_RECENT_TASKS
                if excess > 0:
                    removable = [
                        tid for tid, task in self.tasks.items()
                        if task['status'] in ('done', 'failed', 'cancelled') and tid not in protected_task_ids
                    ]
                    if len(removable) < excess:
                        raise MarketError(L10NAPI.t('Too many active market download tasks; try again shortly'))
                    for task_id in removable[:excess]:
                        del self.tasks[task_id]

                for spec, staged in zip(specs, matched_staged):
                    existing_task = next(
                        (
                            task for task in self.tasks.values()
                            if task['status'] in ('queued', 'downloading', 'staging')
                            and task['namespace'] == spec['namespace']
                            and task['tag'] == spec['tag']
                            and task['source_id'] == spec['source_id']
                        ),
                        None,
                    )
                    if existing_task is not None:
                        created.append(existing_task)
                        continue
                    if staged is not None:
                        staged['deadline'] = time.monotonic() + pluginFileAPI.STAGE_TTL
                        stage_summary = pluginFileAPI._stage_summary(staged, scanned_files)
                        existing_done = next(
                            (
                                task for task in self.tasks.values()
                                if task['status'] == 'done'
                                and task.get('upload_id') == staged['upload_id']
                                and task['namespace'] == spec['namespace']
                                and task['tag'] == spec['tag']
                                and task['source_id'] == spec['source_id']
                            ),
                            None,
                        )
                        if existing_done is not None:
                            existing_done['stage_summary'] = stage_summary
                            existing_done['updated_at'] = now_iso
                            created.append(existing_done)
                            continue
                        task_id = secrets.token_hex(16)
                        done_task = {
                            'task_id': task_id,
                            'source_id': spec['source_id'],
                            'source_name': spec['source_name'],
                            'namespace': spec['namespace'],
                            'name': spec['name'],
                            'tag': spec['tag'],
                            'version': spec['version'],
                            'svn': spec['svn'],
                            'target_dir': spec['target_dir'],
                            'status': 'done',
                            'downloaded': spec['asset']['size'],
                            'total': spec['asset']['size'],
                            'percent': 100,
                            'speed_bps': 0,
                            'mirror_id': '',
                            'resumed_from': 0,
                            'upload_id': staged['upload_id'],
                            'stage_summary': stage_summary,
                            'error': None,
                            'cancelled': False,
                            'attempts': [],
                            'created_at': now_iso,
                            'updated_at': now_iso,
                            'cancel_event': threading.Event(),
                            'active_response': None,
                            'spec': spec,
                        }
                        self.tasks[task_id] = done_task
                        created.append(done_task)
                        continue
                    task_id = secrets.token_hex(16)
                    task = {
                        'task_id': task_id,
                        'source_id': spec['source_id'],
                        'source_name': spec['source_name'],
                        'namespace': spec['namespace'],
                        'name': spec['name'],
                        'tag': spec['tag'],
                        'version': spec['version'],
                        'svn': spec['svn'],
                        'target_dir': spec['target_dir'],
                        'status': 'queued',
                        'downloaded': 0,
                        'total': spec['asset']['size'],
                        'percent': 0,
                        'speed_bps': 0,
                        'mirror_id': '',
                        'resumed_from': 0,
                        'upload_id': None,
                        'stage_summary': None,
                        'error': None,
                        'cancelled': False,
                        'attempts': [],
                        'created_at': now_iso,
                        'updated_at': now_iso,
                        'cancel_event': threading.Event(),
                        'active_response': None,
                        'spec': spec,
                    }
                    self.tasks[task_id] = task
                    created.append(task)
                    new_tasks.append(task)

                snapshots = [self._task_public_dict(task) for task in created]
                for task in new_tasks:
                    self.executor.submit(self._run_download_task, task['task_id'])
        return {
            'ok': True,
            'task_id': snapshots[0]['task_id'],
            'task_ids': [item['task_id'] for item in snapshots],
            'tasks': snapshots,
        }

    def cancel_task(self, task_id):
        with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                raise MarketNotFoundError(L10NAPI.t('Market download task does not exist'))
            if task['status'] in ('done', 'failed', 'cancelled'):
                return self._task_public_dict(task)
            task['cancel_event'].set()
            task['cancelled'] = True
            resp = task.get('active_response')
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        with self.lock:
            return self._task_public_dict(task)

    def _cleanup_task_files(self, task_id):
        directory = self.download_dir
        for suffix in ('.part', '.meta.json'):
            try:
                (directory / f'{task_id}{suffix}').unlink(missing_ok=True)
            except OSError:
                pass

    def _write_part_meta(self, meta_path, payload):
        try:
            meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError:
            pass

    def _publish_progress(self, task):
        self.host.publish('events', {
            'type': 'market_task_progress',
            'task_id': task['task_id'],
            'source_id': task['source_id'],
            'namespace': task['namespace'],
            'tag': task['tag'],
            'downloaded': task['downloaded'],
            'total': task['total'],
            'percent': task['percent'],
            'speed_bps': task['speed_bps'],
            'mirror_id': task['mirror_id'],
            'resumed_from': task['resumed_from'],
        })

    def _fail_task(self, task, message, *, cancelled=False):
        self._cleanup_task_files(task['task_id'])
        with self.lock:
            if task['cancel_event'].is_set():
                cancelled = True
                message = L10NAPI.t('Market download was cancelled')
            task['active_response'] = None
            task['status'] = 'cancelled' if cancelled else 'failed'
            task['cancelled'] = cancelled
            task['error'] = message
            task['speed_bps'] = 0
            task['updated_at'] = utc_now_iso()
            attempts = list(task['attempts'])
        self.host.publish('events', {
            'type': 'market_task_failed',
            'task_id': task['task_id'],
            'source_id': task['source_id'],
            'namespace': task['namespace'],
            'tag': task['tag'],
            'cancelled': cancelled,
            'error': message,
            'attempts': attempts,
        })

    def _run_download_task(self, task_id):
        with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                return
            if task['cancel_event'].is_set():
                self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
                return
            task['status'] = 'downloading'
            task['updated_at'] = utc_now_iso()
            spec = task['spec']
            mirrors_doc = self._mirrors_for_config(spec['effective_config'])
            probes = copy.deepcopy(self.probe_cache) if time.monotonic() < self.probe_expires_at else {}

        asset = spec['asset']
        expected_size = asset['size']
        expected_sha = asset['sha256']
        allow_private = spec['allow_private_network']
        effective = spec['effective_config']
        net_conf = effective.get('backend_network', {})
        timeout = net_conf.get('timeout_seconds', 30)

        with self.host.plugin_fs_lock:
            self.host.plugin_stage.expire()
            remaining_quota = pluginFileAPI.MAX_STAGE_BYTES - self.host.plugin_stage._staged_bytes()
        if expected_size > pluginFileAPI.MAX_STAGE_FILE_BYTES or expected_size > remaining_quota:
            self._fail_task(task, L10NAPI.t('The uploaded file exceeds the per-file or total staging limit'))
            return

        directory = self.download_dir
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._fail_task(task, str(exc))
            return

        part_path = directory / f'{task_id}.part'
        meta_path = directory / f'{task_id}.meta.json'

        # 最多允许两轮：若首轮因跨镜像续传出现最终 SHA-256 校验失败，删除 .part 从剩余健康候选从 0 重试一次。
        for retry_round in range(2):
            if task['cancel_event'].is_set():
                self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
                return

            candidates = assemble_download_candidates(
                asset,
                mode='backend',
                mirror_config=effective.get('mirror'),
                mirrors_doc=mirrors_doc,
                probe_results=probes,
                is_broken=self.is_node_broken,
            )
            if not candidates:
                break

            checksum_corrupted = False
            with create_http_session(net_conf) as session:
                for cand in candidates:
                    if task['cancel_event'].is_set():
                        self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
                        return

                    offset = part_path.stat().st_size if part_path.is_file() else 0
                    if offset > expected_size:
                        self._cleanup_task_files(task_id)
                        offset = 0

                    result = self._attempt_candidate_download(
                        session=session,
                        task=task,
                        cand=cand,
                        part_path=part_path,
                        meta_path=meta_path,
                        offset=offset,
                        expected_size=expected_size,
                        expected_sha=expected_sha,
                        allow_private=allow_private,
                        timeout=timeout,
                    )
                    if result == 'cancelled':
                        self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
                        return
                    if result == 'checksum_mismatch':
                        checksum_corrupted = True
                        break
                    if result == 'ok':
                        try:
                            with self.host.plugin_fs_lock:
                                if task['cancel_event'].is_set():
                                    self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
                                    return
                                self.host.plugin_stage.expire()
                                stage_summary = pluginFileAPI._stage_file_path(
                                    self.host,
                                    part_path,
                                    spec['market_meta']['asset_name'],
                                    spec['target_dir'],
                                    source='market',
                                    market_meta=spec['market_meta'],
                                )
                                with self.lock:
                                    cancelled = task['cancel_event'].is_set()
                                    if not cancelled:
                                        task.update(
                                            status='done', downloaded=expected_size, percent=100, speed_bps=0,
                                            upload_id=stage_summary['upload_id'], stage_summary=stage_summary,
                                            updated_at=utc_now_iso(),
                                        )
                                if cancelled:
                                    self.host.plugin_stage.discard(stage_summary['upload_id'])
                                    self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
                                    return
                        except (OSError, ValueError) as exc:
                            self._fail_task(task, str(exc))
                            return
                        finally:
                            self._cleanup_task_files(task_id)

                        self.host.publish('events', {
                            'type': 'market_task_done',
                            'task_id': task['task_id'],
                            'source_id': task['source_id'],
                            'namespace': task['namespace'],
                            'tag': task['tag'],
                            'upload_id': stage_summary['upload_id'],
                            'stage_summary': stage_summary,
                        })
                        return

            if not checksum_corrupted or retry_round >= 1:
                break

        if task['cancel_event'].is_set():
            self._fail_task(task, L10NAPI.t('Market download was cancelled'), cancelled=True)
            return

        with self.lock:
            attempts = list(task['attempts'])
        if attempts:
            detail_msg = '; '.join(f"{item['host']}: {item['error']}" for item in attempts)
            error_msg = L10NAPI.t('All market download candidates failed ({0})', detail_msg)
        else:
            error_msg = L10NAPI.t('No available market download candidates (all mirrors may be in cooldown)')
        self._fail_task(task, error_msg)

    def _record_attempt_failure(self, task, cand, reason, *, trip=True):
        if trip:
            self.trip_node(cand['breaker_key'])
        with self.lock:
            task['active_response'] = None
            task['attempts'].append({
                'mirror_id': cand['mirror_id'],
                'host': cand['host'],
                'error': reason,
            })
            task['updated_at'] = utc_now_iso()

    def _attempt_candidate_download(
        self,
        *,
        session,
        task,
        cand,
        part_path,
        meta_path,
        offset,
        expected_size,
        expected_sha,
        allow_private,
        timeout,
    ):
        headers = {'Accept-Encoding': 'identity'}
        if 0 < offset < expected_size:
            headers['Range'] = f'bytes={offset}-'

        try:
            resp, _ = request_with_redirects(
                session,
                'GET',
                cand['url'],
                headers=headers,
                timeout=timeout,
                stream=True,
                allow_private_network=allow_private,
            )
        except (MarketError, requests.RequestException) as exc:
            self._record_attempt_failure(task, cand, str(exc))
            return 'next'

        if offset > 0 and resp.status_code == 416:
            resp.close()
            self._cleanup_task_files(task['task_id'])
            offset = 0
            try:
                resp, _ = request_with_redirects(
                    session,
                    'GET',
                    cand['url'],
                    headers={'Accept-Encoding': 'identity'},
                    timeout=timeout,
                    stream=True,
                    allow_private_network=allow_private,
                )
            except (MarketError, requests.RequestException) as exc:
                self._record_attempt_failure(task, cand, str(exc))
                return 'next'

        with self.lock:
            task['active_response'] = resp
            task['mirror_id'] = cand['mirror_id']

        try:
            file_mode = 'wb'
            resumed_from = 0
            sha = hashlib.sha256()

            if offset > 0 and resp.status_code == 206:
                raw_cr = resp.headers.get('Content-Range', '').strip()
                match = CONTENT_RANGE_RE.fullmatch(raw_cr)
                if (
                    match is None
                    or match.group(3) == '*'
                    or int(match.group(1)) != offset
                    or int(match.group(3)) != expected_size
                    or int(match.group(2)) != expected_size - 1
                ):
                    self._record_attempt_failure(task, cand, f'Invalid Content-Range: {raw_cr or "missing"}')
                    return 'next'
                with part_path.open('rb') as existing_fp:
                    while True:
                        prefix = existing_fp.read(DOWNLOAD_CHUNK_SIZE)
                        if not prefix:
                            break
                        sha.update(prefix)
                file_mode = 'ab'
                resumed_from = offset
            elif resp.status_code == 200:
                resumed_from = 0
                file_mode = 'wb'
            else:
                self._record_attempt_failure(task, cand, f'HTTP {resp.status_code}', trip=resp.status_code != 404)
                return 'next'

            content_length = resp.headers.get('Content-Length')
            if content_length is not None:
                try:
                    declared_len = int(content_length)
                except ValueError:
                    declared_len = -1
                if declared_len >= 0 and resumed_from + declared_len > min(
                    expected_size, pluginFileAPI.MAX_STAGE_FILE_BYTES
                ):
                    if resumed_from == 0:
                        self._cleanup_task_files(task['task_id'])
                    self._record_attempt_failure(task, cand, 'Declared Content-Length exceeds expected asset size')
                    return 'next'

            downloaded = resumed_from
            started_at = time.perf_counter()
            last_emit = 0.0
            with self.lock:
                task['resumed_from'] = resumed_from
                task['downloaded'] = downloaded
                task['percent'] = min(100, downloaded * 100 // expected_size) if expected_size else 0

            self._write_part_meta(meta_path, {
                'task_id': task['task_id'],
                'source_id': task['source_id'],
                'namespace': task['namespace'],
                'tag': task['tag'],
                'received_bytes': downloaded,
                'expected_size': expected_size,
                'expected_sha256': expected_sha,
                'mirror_id': cand['mirror_id'],
                'updated_at': utc_now_iso(),
            })

            try:
                with part_path.open(file_mode) as out_fp:
                    for chunk in resp.iter_content(chunk_size=DOWNLOAD_CHUNK_SIZE):
                        if task['cancel_event'].is_set():
                            return 'cancelled'
                        if not chunk:
                            continue
                        downloaded += len(chunk)
                        if downloaded > expected_size or downloaded > pluginFileAPI.MAX_STAGE_FILE_BYTES:
                            out_fp.close()
                            self._cleanup_task_files(task['task_id'])
                            self._record_attempt_failure(task, cand, 'Streamed bytes exceeded expected asset size')
                            return 'next'
                        out_fp.write(chunk)
                        sha.update(chunk)
                        now_perf = time.perf_counter()
                        if now_perf - last_emit >= 0.12 or downloaded == expected_size:
                            elapsed = max(0.001, now_perf - started_at)
                            speed_bps = int((downloaded - resumed_from) / elapsed)
                            with self.lock:
                                task['downloaded'] = downloaded
                                task['percent'] = min(100, downloaded * 100 // expected_size) if expected_size else 0
                                task['speed_bps'] = speed_bps
                                task['updated_at'] = utc_now_iso()
                            self._publish_progress(task)
                            last_emit = now_perf
                    out_fp.flush()
            except (OSError, requests.RequestException) as exc:
                if task['cancel_event'].is_set():
                    return 'cancelled'
                actual_saved = part_path.stat().st_size if part_path.is_file() else 0
                self._write_part_meta(meta_path, {
                    'task_id': task['task_id'],
                    'source_id': task['source_id'],
                    'namespace': task['namespace'],
                    'tag': task['tag'],
                    'received_bytes': actual_saved,
                    'expected_size': expected_size,
                    'expected_sha256': expected_sha,
                    'mirror_id': cand['mirror_id'],
                    'updated_at': utc_now_iso(),
                })
                self._record_attempt_failure(task, cand, str(exc))
                return 'next'

            if task['cancel_event'].is_set():
                return 'cancelled'

            if downloaded < expected_size:
                self._write_part_meta(meta_path, {
                    'task_id': task['task_id'],
                    'source_id': task['source_id'],
                    'namespace': task['namespace'],
                    'tag': task['tag'],
                    'received_bytes': downloaded,
                    'expected_size': expected_size,
                    'expected_sha256': expected_sha,
                    'mirror_id': cand['mirror_id'],
                    'updated_at': utc_now_iso(),
                })
                self._record_attempt_failure(
                    task,
                    cand,
                    f'Incomplete stream ({downloaded}/{expected_size} bytes)',
                )
                return 'next'

            actual_sha = sha.hexdigest()
            if actual_sha != expected_sha:
                self._cleanup_task_files(task['task_id'])
                self._record_attempt_failure(task, cand, 'SHA-256 verification failed')
                return 'checksum_mismatch'

            self.clear_node(cand['breaker_key'])
            return 'ok'
        finally:
            with self.lock:
                task['active_response'] = None
            resp.close()


def register_routes(host):
    app = host.app
    manager = MarketManager(host)
    host.plugin_market = manager

    def check_auth_revision():
        with host.lock:
            if host.credentials is None or g.webui_auth_revision != host.credentials['revision']:
                abort(401)

    @app.errorhandler(MarketError)
    def handle_market_error(error):
        payload = {'ok': False, 'error': str(error), 'code': error.code}
        if error.errors:
            payload['errors'] = error.errors
        if error.http_status == 409:
            payload['conflict'] = True
        return jsonify(payload), error.http_status

    @app.get('/api/plugins/market/config')
    def market_config_get():
        check_auth_revision()
        document, effective, revision, overrides, error = manager.get_effective_config()
        return jsonify(
            ok=True,
            config=effective,
            persisted_config=document if document is not None else copy.deepcopy(DEFAULT_MARKET_CONFIG),
            revision=revision,
            overrides=overrides,
            config_error=error,
        )

    @app.put('/api/plugins/market/config')
    def market_config_put():
        check_auth_revision()
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
            raise MarketError(L10NAPI.t('Read the plugin market config and revision before saving'))
        raw_config = body.get('config') if isinstance(body.get('config'), dict) else body
        normalized = validate_and_normalize_market_config(raw_config, restore_missing_builtin=False)

        with manager.lock:
            current_doc, error = load_market_config_document(host.root)
            if current_doc is None:
                raise MarketConflictError(error)
            current_rev = market_config_revision(current_doc)
            if body['revision'] != current_rev:
                raise MarketConflictError(
                    L10NAPI.t('Plugin market settings were changed by another window; refresh and retry')
                )
            save_market_config_document(host.root, normalized)
            new_rev = market_config_revision(normalized)
            effective, overrides = apply_market_env_overrides(normalized)

        return jsonify(
            ok=True,
            config=effective,
            persisted_config=normalized,
            revision=new_rev,
            overrides=overrides,
            config_error=None,
        )

    @app.get('/api/plugins/market/runtime')
    def market_runtime_get():
        check_auth_revision()
        return jsonify(manager.get_runtime_snapshot())

    @app.get('/api/plugins/market/catalog')
    def market_catalog_get():
        check_auth_revision()
        refresh = request.args.get('refresh') in ('1', 'true', 'yes')
        return jsonify(manager.get_catalog(refresh=refresh))

    @app.get('/api/plugins/market/catalog/cache')
    def market_catalog_cache_get():
        check_auth_revision()
        return jsonify(manager.get_catalog_cache_state())

    @app.post('/api/plugins/market/catalog/ingest')
    def market_catalog_ingest_post():
        check_auth_revision()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise MarketError(L10NAPI.t('Market ingest payload must be an object'))
        return jsonify(manager.ingest_catalog(body))

    @app.get('/api/plugins/market/plugin')
    def market_plugin_get():
        check_auth_revision()
        namespace = request.args.get('namespace', '')
        source_id = request.args.get('source_id') or None
        refresh = request.args.get('refresh') in ('1', 'true', 'yes')
        return jsonify(manager.get_detail(namespace, source_id=source_id, refresh=refresh))

    @app.post('/api/plugins/market/plugin/ingest')
    def market_plugin_ingest_post():
        check_auth_revision()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise MarketError(L10NAPI.t('Market ingest payload must be an object'))
        return jsonify(manager.ingest_detail(body))

    @app.get('/api/plugins/market/bundle')
    def market_bundle_get():
        check_auth_revision()
        bundle_id = request.args.get('bundle_id', '')
        source_id = request.args.get('source_id') or None
        refresh = request.args.get('refresh') in ('1', 'true', 'yes')
        return jsonify(manager.get_bundle_detail(bundle_id, source_id=source_id, refresh=refresh))

    @app.post('/api/plugins/market/bundle/ingest')
    def market_bundle_ingest_post():
        check_auth_revision()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise MarketError(L10NAPI.t('Market ingest payload must be an object'))
        return jsonify(manager.ingest_bundle_detail(body))

    @app.post('/api/plugins/market/mirrors/probe')
    def market_mirrors_probe():
        check_auth_revision()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            raise MarketError(L10NAPI.t('Probe request body must be a JSON object'))
        return jsonify(
            manager.probe_mirrors(
                timeout_ms=body.get('timeout_ms'),
                max_bytes=body.get('max_bytes'),
            )
        )

    @app.post('/api/plugins/market/install')
    def market_install_post():
        check_auth_revision()
        body = request.get_json(silent=True)
        return jsonify(manager.enqueue_install(body)), 202

    @app.get('/api/plugins/market/tasks')
    def market_tasks_get():
        check_auth_revision()
        return jsonify(ok=True, tasks=manager.list_tasks())

    @app.post('/api/plugins/market/tasks/<task_id>/cancel')
    def market_task_cancel(task_id):
        check_auth_revision()
        return jsonify(ok=True, task=manager.cancel_task(task_id))
