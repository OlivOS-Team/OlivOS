# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tools/release/resolve_publish_version.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   解析并校验 PyPI 发布版本，支持 beta/rc 等预发布 tag
'''

import argparse
import re
import sys
from pathlib import Path

from packaging.version import InvalidVersion, Version


VALID_TARGETS = ('pypi', 'testpypi')
PROJECT_VERSION_PATTERN = re.compile(
    r'(?m)(^\[project\]\n(?:.*\n)*?version\s*=\s*)"([^"]*)"'
)


def _parse_version(value, label):
    try:
        return Version(value)
    except InvalidVersion as exc:
        raise ValueError('%s 不是合法的 PEP 440 版本：%s' % (label, value)) from exc


def read_project_version(path):
    text = Path(path).read_text(encoding='utf-8')
    match = PROJECT_VERSION_PATTERN.search(text)
    if match is None:
        raise ValueError('无法在 %s 中定位 [project].version' % path)
    return match.group(2)


def write_project_version(path, new_version):
    target = Path(path)
    text = target.read_text(encoding='utf-8')
    updated, count = PROJECT_VERSION_PATTERN.subn(
        lambda match: '%s"%s"' % (match.group(1), new_version),
        text,
        count=1,
    )
    if count != 1:
        raise ValueError('无法在 %s 中定位 [project].version' % path)
    target.write_text(updated, encoding='utf-8')


def resolve_publish_version(project_version, tag, target='pypi'):
    if target not in VALID_TARGETS:
        raise ValueError('未知发布目标：%s' % target)
    current = _parse_version(project_version, '项目版本')
    if not tag:
        if target == 'pypi':
            raise ValueError('发布到 PyPI 必须由版本 tag 触发；手动触发仅用于 TestPyPI 验证')
        return str(current)
    wanted = _parse_version(tag, '发布 tag')
    if wanted == current:
        return str(wanted)
    if wanted.is_prerelease and not current.is_prerelease and wanted.release == current.release:
        return str(wanted)
    raise ValueError('发布 tag %s（%s）与 [project].version %s 不一致' % (tag, wanted, current))


def main(argv=None):
    parser = argparse.ArgumentParser(description='解析并校验 PyPI 发布版本')
    parser.add_argument('--pyproject', default='pyproject.toml', help='pyproject.toml 路径')
    parser.add_argument('--tag', default='', help='版本 tag；手动从分支触发时留空')
    parser.add_argument('--target', default='pypi', choices=VALID_TARGETS, help='发布目标')
    parser.add_argument('--apply', action='store_true', help='按预发布 tag 覆写 pyproject.toml 的 [project].version')
    args = parser.parse_args(argv)
    try:
        project_version = read_project_version(args.pyproject)
        resolved = resolve_publish_version(project_version, args.tag, args.target)
        if args.apply and resolved != project_version:
            write_project_version(args.pyproject, resolved)
            print('已按 tag %s 将项目版本由 %s 覆写为 %s' % (args.tag, project_version, resolved))
        else:
            print('发布版本：%s（目标：%s）' % (resolved, args.target))
    except ValueError as exc:
        print('发布版本校验失败：%s' % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
