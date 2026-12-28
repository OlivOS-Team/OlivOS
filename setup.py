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
    version='1.1.0',
    description='OlivOS - Witness Union',
    long_description=long_description,
    long_description_content_type='text/markdown',
    author='OlivOS-Team',
    author_email='lunzhipenxil@gmail.com',
    url='https://github.com/OlivOS-Team/OlivOS',
    install_requires=[
        'Flask',
        "Flask==2.2.5; python_version >= '3.8'",
        "Werkzeug==2.2.2; python_version < '3.14'",
        "Werkzeug==2.3.8; python_version >= '3.14'",
        "gevent==25.5.1; python_version == '3.10'",
        "gevent; python_version != '3.10'",
        (
            "Pillow==9.3.0; python_version < '3.12' and platform_python_implementation != 'PyPy' "
            "and (sys_platform != 'win32' or platform_machine != 'ARM64')"
        ),
        (
            "Pillow==10.4.0; python_version >= '3.8' and python_version < '3.12' and "
            "platform_python_implementation != 'PyPy' and sys_platform == 'win32' and "
            "platform_machine == 'ARM64'"
        ),
        "Pillow>=12.3.0; python_version >= '3.12' and platform_python_implementation != 'PyPy'",
        "Pillow>=11.2.1; python_version >= '3.9' and platform_python_implementation == 'PyPy'",
        'psutil',
        'pystray',
        'requests',
        'certifi>=2026.11.20',
        'requests-toolbelt',
        'rsa',
        "cryptography; sys_platform != 'win32' or platform_machine != 'ARM64'",
        "cryptography==46.0.0; python_version >= '3.8' and sys_platform == 'win32' and platform_machine == 'ARM64'",
        'websocket-client',
        'websockets',
        'aiohttp',
        'qrcode',
        'brotli',
        "pyjson5; platform_python_implementation != 'PyPy'",
        "pywebview>=4.0.2; platform_python_implementation != 'PyPy'",
        'filetype',
        "grpcio; (sys_platform != 'win32' or platform_machine != 'ARM64') and platform_python_implementation != 'PyPy'",
        (
            "grpcio-tools; (sys_platform != 'win32' or platform_machine != 'ARM64') "
            "and platform_python_implementation != 'PyPy'"
        ),
        'protobuf',
        'APScheduler==3.10.4',
        "setuptools<82; python_version < '3.12'",
        "setuptools; python_version >= '3.12'",
        'pytz>=2024.1',
        'tzlocal>=4.3.1,<6',
        'tzdata',
        # PyPy 运行时依赖选版（仅 platform_python_implementation == 'PyPy' 生效）
        "gevent==26.9.0; platform_python_implementation == 'PyPy' and python_version >= '3.11'",
        "Pillow==12.3.0; platform_python_implementation == 'PyPy' and python_version >= '3.10'",
        "psutil==7.2.2; platform_python_implementation == 'PyPy'",
        "cryptography==50.0.1; platform_python_implementation == 'PyPy' and python_version >= '3.9'",
        "brotli==1.2.1; platform_python_implementation == 'PyPy'",
        "Flask==2.0.2; python_version == '3.7'",
        "gevent==21.12.0; python_version == '3.7'",
        "psutil==5.9.0; python_version == '3.7'",
        "pystray==0.19.4; python_version == '3.7'",
        "requests==2.28.1; python_version == '3.7'",
        "requests-toolbelt==0.9.1; python_version == '3.7'",
        "rsa==4.9; python_version == '3.7'",
        "cryptography==3.4.8; python_version == '3.7'",
        "websocket-client==1.4.2; python_version == '3.7'",
        "websockets==10.1; python_version == '3.7'",
        "aiohttp==3.7.4; python_version == '3.7'",
        "qrcode==7.3.1; python_version == '3.7'",
        "grpcio==1.51.3; python_version == '3.7'",
        "grpcio-tools==1.51.3; python_version == '3.7'",
        "protobuf==4.24.4; python_version == '3.7'",
        "pywin32; sys_platform == 'win32' and platform_python_implementation != 'PyPy'",
        "pywin32-ctypes; sys_platform == 'win32' and platform_python_implementation == 'PyPy'",
    ],
    license='AGPLv3 License',
    packages=setuptools.find_packages(),
    py_modules=['olivos_booter'],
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
        'Programming Language :: Python :: 3',
        'Programming Language :: Python :: 3.7',
        'Programming Language :: Python :: 3.10',
        'Programming Language :: Python :: 3.11',
        'Programming Language :: Python :: 3.12',
        'Programming Language :: Python :: 3.13',
        'Programming Language :: Python :: 3.14',
        'Programming Language :: Python :: 3.15',
    ],
)
