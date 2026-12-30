# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/hook_pack_cli.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import os
import platform

# PyInstaller 将本文件作为 CLI 产物的 runtime hook 执行时，__name__ 为 __main__；
# 作为 OlivOS.hook 导入时则不设置标记，避免影响 GUI、调试和 Linux/macOS 构建。
if __name__ == '__main__':
    os.environ['OLIVOS_CLI'] = '1'

# pillow
from PIL import Image

# sqlite
import sqlite3

# win
if platform.system() == 'Windows':
    import win32com.client
    import winsound
    import pythoncom
    import webview

# ext pack
# lxml
from lxml import etree

# yaml
import yaml

# pyjson5
import pyjson5

# cryptography (qqGuildv2 webhook Ed25519)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# openpyxl
import openpyxl

# aiohttp
import aiohttp

# qrcode
import qrcode

# weblib
import certifi
import httpx
import prompt_toolkit
import regex
import rich
import smtplib
import email

# stdlib (commonly used by plugins, avoid PyInstaller/Nuitka omission)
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

import sys
