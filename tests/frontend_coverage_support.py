# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/frontend_coverage_support.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   WebUI 前端覆盖率采集与 raw 数据辅助函数。
'''

import gzip
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit


COVERAGE_FLAG = 'OLIVOS_WEBUI_COVERAGE'
COVERAGE_DIR_ENV = 'OLIVOS_WEBUI_COVERAGE_DIR'
COVERAGE_SCHEMA = 1
COVERED_SCRIPT_NAMES = frozenset(('app.js', 'theme.js'))


def repo_root():
    return Path(__file__).resolve().parents[1]


def coverage_enabled():
    return os.environ.get(COVERAGE_FLAG) == '1'


def coverage_directory():
    root = repo_root()
    configured = os.environ.get(COVERAGE_DIR_ENV)
    path = Path(configured) if configured else Path('test-results/frontend-coverage')
    if not path.is_absolute():
        path = root / path
    return path.resolve()


def reset_raw_coverage(directory):
    """Remove raw payloads from an earlier run before collecting new coverage."""
    raw_directory = Path(directory) / 'raw'
    if raw_directory.is_dir():
        shutil.rmtree(raw_directory)
    return raw_directory


def prepare_frontend_coverage():
    """Clear stale raw payloads when coverage collection is requested."""
    if coverage_enabled():
        reset_raw_coverage(coverage_directory())


def _script_name(url):
    if not isinstance(url, str):
        return None
    try:
        path = urlsplit(url).path
    except ValueError:
        return None
    if not path.startswith('/static/'):
        return None
    name = path.rsplit('/', 1)[-1]
    return name if name in COVERED_SCRIPT_NAMES else None


def filter_coverage_scripts(result):
    """Keep only WebUI scripts while retaining a count of ignored CDP entries."""
    scripts = []
    ignored = 0
    for item in result or []:
        if not isinstance(item, dict):
            ignored += 1
            continue
        name = _script_name(item.get('url'))
        if name is None:
            ignored += 1
            continue
        scripts.append({
            'name': name,
            'url': item.get('url', ''),
            'scriptId': item.get('scriptId'),
            'functions': item.get('functions', []),
        })
    return scripts, ignored


@lru_cache(maxsize=1)
def git_head():
    try:
        result = subprocess.run(
            ['git', 'rev-parse', 'HEAD'], cwd=repo_root(), capture_output=True,
            check=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def write_coverage_payload(directory, *, nodeid, outcome, scripts, ignored_script_count=0,
                           error=None, collected_at=None):
    """Write one compressed raw V8 payload for later Istanbul conversion."""
    directory = Path(directory)
    raw_directory = directory / 'raw'
    raw_directory.mkdir(parents=True, exist_ok=True)
    collected_at = collected_at or datetime.now(timezone.utc).isoformat()
    payload = {
        'schema': COVERAGE_SCHEMA,
        'nodeid': nodeid,
        'outcome': outcome,
        'collected_at': collected_at,
        'git_head': git_head(),
        'ignored_script_count': ignored_script_count,
        'error': error,
        'scripts': scripts,
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    # 同一测试可能连续写入正常负载与 incomplete 标记；Windows 时钟分辨率下
    # time_ns 可能相同，必须加随机后缀避免两个文件重名互相覆盖。
    unique = f'{nodeid}\0{outcome}\0{collected_at}\0{time.time_ns()}\0{secrets.token_hex(8)}'.encode('utf-8')
    digest = hashlib.sha256(unique).hexdigest()[:20]
    path = raw_directory / f'{digest}.json.gz'
    path.write_bytes(gzip.compress(encoded, compresslevel=6))
    return path
