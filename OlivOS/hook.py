# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/hook.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import platform
import sys

# PyInstaller 将本文件作为 CLI 产物的 runtime hook 执行时，__name__ 为 __main__；
# 作为 OlivOS.hook 导入时则不设置标记，避免影响 GUI、调试和 Linux/macOS 构建。
if __name__ == '__main__':
    import os
    os.environ['OLIVOS_CLI'] = '1'

# pillow
from PIL import Image

# sqlite
import sqlite3

# pyjson5
import pyjson5

# win
if platform.system() == 'Windows':
    import win32com.client
    import pythoncom
    import webview

# 以下依赖仅在打包产物（PyInstaller / Nuitka）中静态收集并预加载；
# 源码运行保持轻量，不要求安装 extend 依赖。
if getattr(sys, 'frozen', False) or '__compiled__' in globals():
    # win
    if platform.system() == 'Windows':
        import winsound

    # ext pack
    # lxml
    from lxml import etree

    # yaml
    import yaml

    # cryptography (qqGuildv2 webhook Ed25519)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    # openpyxl
    import openpyxl

    # aiohttp
    import aiohttp

    # gevent（核心运行时已改用 aiohttp 桥接，仅随 extend 保留供插件生态使用）
    import gevent

    # qrcode
    import qrcode

    # weblib
    import certifi
    import httpx
    import prompt_toolkit
    import regex
    import rich

    # stdlib (commonly used by plugins, avoid PyInstaller/Nuitka omission)
    import smtplib
    import email
    import _markupbase
    import ast
    import binascii
    import bz2
    import calendar
    import colorsys
    import configparser
    import csv
    import decimal
    import difflib
    import fnmatch
    import glob
    import gzip
    import html.entities
    import html.parser
    import http.cookiejar
    import http.cookies
    import http.server
    import shlex
    import statistics
    import tarfile
    import urllib.error
    import urllib.request
    import xml.dom.minidom
    import xml.etree.ElementTree
    import xml.sax.saxutils

# HIDE_STDIO 由 OlivOS.spec 打包前生成，仅 PyInstaller 构建存在；源码与 Nuitka 缺省 False。
HIDE_STDIO = False
if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
    try:
        from _olivos_build_flags import HIDE_STDIO
    except ImportError:
        pass

# Are we running in a PyInstaller bundle
# https://pyinstaller.org/en/stable/runtime-information.html#run-time-information
if HIDE_STDIO and getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
    class NullOutput(object):
        def write(self, string):
            pass

        def isatty(self):
            return False

    sys.stdout = NullOutput()
    sys.stderr = NullOutput()
