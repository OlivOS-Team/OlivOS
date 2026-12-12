"""Build-time metadata shared by PyInstaller and the artifact check."""

import json
import re
from pathlib import Path

PLATFORMS = {
    'windows-x64-gui', 'windows-arm64-gui', 'windows-x64-cli', 'windows-arm64-cli',
    'linux-x64-cli', 'linux-arm64-cli', 'macos-x64-cli', 'macos-arm64-cli',
}
VERSION = re.compile(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}')


def identity_source(root, env):
    platform = env.get('OLIVOS_RELEASE_PLATFORM')
    ref_type = env.get('GITHUB_REF_TYPE')
    ci = ref_type == 'branch' and env.get('GITHUB_ACTIONS') == 'true'
    identity = channel = None
    if platform in PLATFORMS and (ci or ref_type == 'tag'):
        root = Path(root)
        info = (root / 'OlivOS/core/info/infoAPI.py').read_text(encoding='utf-8')
        version, = re.findall(r'''^OlivOS_Version[ \t]*=[ \t]*['"]([^'"]+)['"]''', info, flags=re.MULTILINE)
        svn, = re.findall(r'^OlivOS_SVN[ \t]*=[ \t]*([0-9]+)[ \t]*(?:#.*)?$', info, flags=re.MULTILINE)
        svn = int(svn)
        if len(version) > 61 or not VERSION.fullmatch(version):
            raise ValueError('Invalid OlivOS_Version for update identity')
        tag = version + '-ci' if ci else env.get('GITHUB_REF_NAME', '')
        if ci:
            channel = 'ci'
        else:
            for name in ('latest', 'beta'):
                manifest = json.loads((root / (name + '.json')).read_text(encoding='utf-8'))
                if manifest.get('tag') != tag:
                    continue
                if (channel is not None or manifest.get('channel') != name or manifest.get('version') != version
                        or type(manifest.get('svn')) is not int or manifest['svn'] != svn
                        or not tag or len(tag) > 255 or any(c.isspace() or not c.isprintable() for c in tag)
                        or re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-ci', tag)):
                    raise ValueError('Release tag has inconsistent update metadata')
                channel = name
        if channel is not None:
            identity = {'tag': tag, 'svn': svn, 'platform': platform}
    return 'IDENTITY = %r\nCHANNEL = %r\n' % (identity, channel)
