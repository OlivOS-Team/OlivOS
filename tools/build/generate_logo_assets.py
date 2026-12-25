# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tools/build/generate_logo_assets.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   从高分辨率方形源图生成 WebUI/PWA 图标、Windows ICO 与内嵌 base64 副本
'''

# 用法：python tools/build/generate_logo_assets.py <source.png>
# 源图应为不透明的正方形 PNG（如 2048×2048 的纯色品牌底图），不在仓库内分发。

import argparse
import base64
import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = ROOT / 'OlivOS/webUI/static'
ICO_PATH = ROOT / 'resource/favoricon.ico'
INLINE_DATA_PATH = ROOT / 'OlivOS/core/inlineData/data.py'

LANCZOS = getattr(Image, 'Resampling', Image).LANCZOS

SQUARE_ASSETS = (
    ('logo.png', 256),
    ('icon-192.png', 192),
    ('icon-512.png', 512),
    ('apple-touch-icon.png', 180),
)
MASKABLE_SIZE = 512
MASKABLE_SCALE = 360
MASKABLE_OFFSET = 76
ICO_SIZE = 256


def load_source(path):
    source_path = Path(path).expanduser()
    if not source_path.is_file():
        raise SystemExit('Source image not found: ' + str(source_path))
    with Image.open(source_path) as image:
        if image.format != 'PNG':
            raise SystemExit('Source image must be a PNG: ' + str(source_path))
        if image.width != image.height:
            raise SystemExit('Source image must be square: ' + str(source_path))
        return image.convert('RGBA')


def save_png(image, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format='PNG', optimize=True)


def update_inline_favoricon(ico_bytes):
    content = INLINE_DATA_PATH.read_bytes()
    pattern = re.compile(rb"(favoricon\s*=\s*')([^']*)(')")
    encoded = base64.b64encode(ico_bytes)
    updated, count = pattern.subn(lambda match: match.group(1) + encoded + match.group(3), content)
    if count != 1:
        raise SystemExit('Expected exactly one favoricon assignment in ' + str(INLINE_DATA_PATH))
    if updated != content:
        INLINE_DATA_PATH.write_bytes(updated)


def generate_logo_assets(source_path):
    source = load_source(source_path)
    logo = source.resize((256, 256), LANCZOS)
    save_png(logo, STATIC_DIR / 'logo.png')
    for name, size in SQUARE_ASSETS[1:]:
        save_png(source.resize((size, size), LANCZOS), STATIC_DIR / name)
    background = source.getpixel((0, 0))
    maskable = Image.new('RGBA', (MASKABLE_SIZE, MASKABLE_SIZE), background)
    maskable.paste(
        logo.resize((MASKABLE_SCALE, MASKABLE_SCALE), LANCZOS),
        (MASKABLE_OFFSET, MASKABLE_OFFSET),
    )
    save_png(maskable, STATIC_DIR / 'icon-maskable-512.png')
    ICO_PATH.parent.mkdir(parents=True, exist_ok=True)
    logo.save(ICO_PATH, format='ICO', sizes=[(ICO_SIZE, ICO_SIZE)], bitmap_format='bmp')
    with Image.open(ICO_PATH) as ico:
        if ico.size != (ICO_SIZE, ICO_SIZE) or ico.ico.sizes() != {(ICO_SIZE, ICO_SIZE)}:
            raise SystemExit('Generated ICO has unexpected dimensions: ' + str(ICO_PATH))
        if ico.convert('RGBA').tobytes() != logo.tobytes():
            raise SystemExit('Generated ICO pixels do not match logo.png')
    update_inline_favoricon(ICO_PATH.read_bytes())
    return [name for name, _ in SQUARE_ASSETS] + ['icon-maskable-512.png', 'resource/favoricon.ico',
                                                  'OlivOS/core/inlineData/data.py']


def main(argv=None):
    parser = argparse.ArgumentParser(description='Generate OlivOS logo assets from a square PNG source.')
    parser.add_argument('source', help='path to the square opaque PNG source image')
    args = parser.parse_args(argv)
    outputs = generate_logo_assets(args.source)
    print('Generated: ' + ', '.join(outputs))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
