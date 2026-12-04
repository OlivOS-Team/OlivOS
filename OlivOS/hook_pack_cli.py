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

import platform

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

import sys
