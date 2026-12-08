# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tools/build/bundle_themes.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   将 themes/<id>/ 源目录打包为 themeData.js 与 themes.css
'''

# 源码运行时由 WebUI 路由按需渲染；此工具用于打包/发布前写入静态资源，
# 以及 --check / --split 的手动校验。

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'OlivOS/webUI'))
import themeBundleAPI  # noqa: E402

STATIC = ROOT / 'OlivOS/webUI/static'
DATA_TARGET = STATIC / 'themeData.js'
CSS_TARGET = STATIC / 'themes.css'
BEHAVIOR_TARGET = STATIC / 'themeBehaviors.js'


def main(argv=None):
    parser = argparse.ArgumentParser(description='Bundle OlivOS webUI theme definitions.')
    parser.add_argument('--check', action='store_true', help='check generated files are current')
    parser.add_argument('--split', metavar='DIR', help='also emit per-theme files into DIR')
    args = parser.parse_args(argv)
    try:
        themes = themeBundleAPI.load_themes()
        data, css, behaviors = themeBundleAPI.render_bundles()
    except ValueError as exc:
        print(str(exc))
        return 1
    if args.split:
        themeBundleAPI.write_split(themes, Path(args.split))
    if args.check:
        stale = []
        for path, expected in ((DATA_TARGET, data), (CSS_TARGET, css),
                               (BEHAVIOR_TARGET, behaviors)):
            actual = path.read_text(encoding='utf-8') if path.is_file() else None
            if actual != expected:
                stale.append(str(path))
        if stale:
            print('generated theme files are stale: ' + ', '.join(stale))
            return 1
        print(f'theme bundle is current ({len(themes)} themes).')
        return 0
    themeBundleAPI.write_bundles(STATIC)
    print(f'Bundled {len(themes)} themes -> {DATA_TARGET.name}, {CSS_TARGET.name}, '
          f'{BEHAVIOR_TARGET.name}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
