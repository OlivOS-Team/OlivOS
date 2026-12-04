# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   cli_main.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   Windows CLI 打包入口：默认关闭本地 GUI
'''

import sys

# Windows 控制台可能使用 GBK；启动 banner 含 Unicode 字符，必须避免编码异常。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass


def cli_argv(argv=None):
    """CLI 产物默认无 GUI；密码重置仍要求单独使用原参数。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    if '--reset-webui-password' in argv or '--no-gui' in argv:
        return argv
    return argv + ['--no-gui']


def main_cli():
    from main import main
    main(cli_argv())


if __name__ == '__main__':
    main_cli()
