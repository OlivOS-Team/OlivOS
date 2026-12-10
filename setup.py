# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/
@File      :   setup.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   None
'''

import setuptools

with open('README.md', 'r', encoding='utf-8') as f:
    long_description = f.read()

setuptools.setup(
    name='olivos',
    version='1.0.8',
    description='OlivOS - Witness Union',
    long_description=long_description,
    long_description_content_type='text/markdown',
    author='OlivOS-Team',
    author_email='lunzhipenxil@gmail.com',
    url='https://github.com/OlivOS-Team/OlivOS',
    install_requires=[
        'flask',
        'Werkzeug==2.2.2',
        'gevent',
        'psutil',
        'requests',
        'certifi>=2026.11.20',
        'pybase64',
        'websockets',
        'websocket-client',
        'pillow==9.3.0',
        'rsa',
        'cryptography',
        'requests_toolbelt',
        'pystray',
        'aiohttp',
        'qrcode',
        'brotli',
        'pyjson5',
        'pywebview',
        'filetype',
        'grpcio',
        'grpcio-tools',
        'protobuf',
        'APScheduler==3.10.4',
        'setuptools<82',
        'pytz>=2024.1',
        'tzlocal>=4.3.1,<6',
        'tzdata',
    ],
    license='AGPLv3 License',
    packages=setuptools.find_packages(),
    py_modules=['olivos_booter', 'olivos_build_info'],
    include_package_data=True,
    package_data={'OlivOS.webUI': ['static/*']},
    entry_points={
        'console_scripts': [
            'olivos = OlivOS.core.boot.bootCLIAPI:main',
        ],
    },
    classifiers=[
        'Operating System :: OS Independent',
        'License :: OSI Approved :: GNU Affero General Public License v3',
        'Programming Language :: Python :: 3'
    ],
)
