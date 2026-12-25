# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tests/test_logo_assets.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

# Logo 与图标资源的一致性：WebUI/PWA 派生图、Windows ICO、内嵌 base64 副本。

import base64
from pathlib import Path

import pytest
from PIL import Image, ImageChops

import OlivOS

ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = ROOT / 'OlivOS/webUI/static'
ICO_PATH = ROOT / 'resource/favoricon.ico'
LANCZOS = getattr(Image, 'Resampling', Image).LANCZOS


@pytest.mark.parametrize('name,size', [
    ('logo.png', 256),
    ('icon-192.png', 192),
    ('icon-512.png', 512),
    ('icon-maskable-512.png', 512),
    ('apple-touch-icon.png', 180),
])
def test_logo_assets_have_expected_dimensions_and_opacity(name, size):
    with Image.open(STATIC_DIR / name) as image:
        assert image.format == 'PNG'
        assert image.size == (size, size)
        assert image.mode == 'RGBA'
        assert image.getchannel('A').getextrema() == (255, 255)


def test_maskable_icon_keeps_safe_padding_and_logo_scale():
    with Image.open(STATIC_DIR / 'logo.png') as logo_image:
        logo = logo_image.convert('RGBA')
    with Image.open(STATIC_DIR / 'icon-maskable-512.png') as maskable_image:
        maskable = maskable_image.convert('RGBA')
    background = logo.getpixel((0, 0))
    for point in ((0, 0), (255, 0), (511, 0), (75, 256), (436, 256), (256, 75), (256, 436)):
        assert maskable.getpixel(point) == background, point
    expected = Image.new('RGBA', (512, 512), background)
    expected.paste(logo.resize((360, 360), LANCZOS), (76, 76))
    diff = ImageChops.difference(maskable, expected)
    assert max(high for _, high in diff.getextrema()) <= 8


def test_favoricon_ico_matches_logo_pixels_and_is_single_frame():
    with Image.open(ICO_PATH) as ico:
        assert ico.format == 'ICO'
        assert ico.size == (256, 256)
        assert ico.ico.sizes() == {(256, 256)}
        ico_pixels = ico.convert('RGBA').tobytes()
    with Image.open(STATIC_DIR / 'logo.png') as logo:
        logo_pixels = logo.convert('RGBA').tobytes()
    assert ico_pixels == logo_pixels


def test_inline_favoricon_matches_ico_bytes():
    ico_bytes = ICO_PATH.read_bytes()
    assert base64.b64decode(OlivOS.data.favoricon) == ico_bytes
