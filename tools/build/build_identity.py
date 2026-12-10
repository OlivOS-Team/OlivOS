import argparse
import ast
import hashlib
import json
import platform
import re
import struct
import sys
import sysconfig
import zipfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[2]
MANIFEST_NAME = 'build-metadata.json'
CHECKSUM_NAME = 'SHA256SUMS'


def read_assignments(path, names):
    values = {}
    tree = ast.parse(Path(path).read_text(encoding='utf-8'), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names:
                    values[target.id] = ast.literal_eval(node.value)
    if set(values) != set(names):
        raise ValueError('Missing static values in %s' % path)
    return values


def read_version(root=ROOT):
    values = read_assignments(Path(root) / 'OlivOS/core/info/infoAPI.py', ('OlivOS_Version', 'OlivOS_SVN'))
    version, svn = values['OlivOS_Version'], values['OlivOS_SVN']
    if not isinstance(version, str) or not version or type(svn) is not int:
        raise ValueError('Invalid static OlivOS version')
    return version, svn


def normalize_arch(machine, bits=None):
    aliases = {
        'amd64': 'x86_64', 'x64': 'x86_64', 'x86_64': 'x86_64', 'win-amd64': 'x86_64',
        'aarch64': 'arm64', 'arm64': 'arm64', 'win-arm64': 'arm64',
        '386': 'x86', 'i386': 'x86', 'i686': 'x86', 'x86': 'x86', 'win32': 'x86',
    }
    arch = aliases.get(machine.lower())
    if arch is None or (arch == 'arm64' and bits == 32):
        raise ValueError('Unsupported executable architecture: %s (%s-bit)' % (machine, bits))
    return 'x86' if arch == 'x86_64' and bits == 32 else arch


def runtime_arch(system):
    machine = sysconfig.get_platform() if system == 'Windows' else platform.machine()
    return normalize_arch(machine, struct.calcsize('P') * 8)


def validate_build_info(info):
    if not isinstance(info, dict):
        raise ValueError('Build identity must be a dictionary')
    choices = {
        'os': ('Windows', 'Linux', 'Darwin'),
        'arch': ('x86_64', 'arm64', 'x86'),
        'variant': ('gui', 'cli', 'console'),
        'packager': ('pyinstaller', 'nuitka'),
        'layout': ('onefile',),
    }
    if type(info.get('protocol')) is not int or info['protocol'] != 1:
        raise ValueError('Unsupported build identity protocol')
    for key, allowed in choices.items():
        if info.get(key) not in allowed:
            raise ValueError('Invalid build identity: %s' % key)
    for key in ('version', 'python_implementation'):
        if not isinstance(info.get(key), str) or not info[key]:
            raise ValueError('Invalid build identity: %s' % key)
    if not isinstance(info.get('python_version'), str) or not re.fullmatch(r'\d+\.\d+', info['python_version']):
        raise ValueError('Invalid build identity: python_version')
    if type(info.get('svn')) is not int or type(info.get('debug')) is not bool:
        raise ValueError('Invalid build identity: svn/debug')
    return info


def make_build_info(packager, cli=False, debug=False, root=ROOT):
    if packager in ('pack', 'source'):
        return {}
    if packager not in ('pyinstaller', 'nuitka'):
        raise ValueError('Unsupported packager: %s' % packager)
    system = platform.system()
    variant = 'cli' if cli else 'console'
    if system == 'Windows' and packager == 'pyinstaller' and not cli and not debug:
        variant = 'gui'
    version, svn = read_version(root)
    return validate_build_info({
        'protocol': 1,
        'os': system,
        'arch': runtime_arch(system),
        'variant': variant,
        'packager': packager,
        'python_implementation': platform.python_implementation(),
        'python_version': '%d.%d' % sys.version_info[:2],
        'debug': debug,
        'version': version,
        'svn': svn,
        'layout': 'onefile',
    })


def prepare_build_info(packager, cli=False, debug=False, root=None):
    info = make_build_info(packager, cli=cli, debug=debug, root=ROOT if root is None else root)
    output = (Path.cwd() if root is None else Path(root)) / 'olivos_build_info.py'
    output.write_text('BUILD_INFO = %r\n' % info, encoding='utf-8')
    return info


def read_build_info(path):
    return read_assignments(path, ('BUILD_INFO',))['BUILD_INFO']


def stream_hash(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


def asset_metadata(path):
    path = Path(path)
    with path.open('rb') as stream:
        digest = stream_hash(stream)
    return {'name': path.name, 'sha256': digest, 'size': path.stat().st_size}


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def executable_names(info):
    return ('OlivOS.exe', 'OlivOS_debug.exe') if info['os'] == 'Windows' else ('OlivOS', 'OlivOS.bin')


def write_manifest(package, build_info):
    info = validate_build_info(read_build_info(build_info))
    package = Path(package)
    executables = [path for path in package.iterdir() if path.is_file() and path.name in executable_names(info)]
    if len(executables) != 1:
        raise ValueError('Expected exactly one OlivOS executable in %s' % package)
    asset = asset_metadata(executables[0])
    manifest = {'build_info': info, 'executable': asset}
    write_json(package / MANIFEST_NAME, manifest)
    (package / CHECKSUM_NAME).write_text('%s  %s\n' % (asset['sha256'], asset['name']), encoding='utf-8')
    return manifest


def release_sidecar(path):
    path = Path(path)
    with zipfile.ZipFile(path) as archive:
        entries = {}
        for entry in archive.infolist():
            name = str(PurePosixPath(entry.filename))
            if name in entries:
                raise ValueError('Duplicate archive entry: %s' % name)
            entries[name] = entry
        manifest = json.loads(archive.read(entries[MANIFEST_NAME]).decode('utf-8'))
        info = validate_build_info(manifest['build_info'])
        asset = manifest['executable']
        if asset['name'] not in executable_names(info):
            raise ValueError('Invalid executable asset name')
        entry = entries[asset['name']]
        with archive.open(entry) as stream:
            digest = stream_hash(stream)
        if digest != asset['sha256'] or entry.file_size != asset['size']:
            raise ValueError('Executable does not match build metadata: %s' % path)
        if archive.testzip() is not None:
            raise ValueError('Corrupt release archive: %s' % path)
    manifest['archive'] = asset_metadata(path)
    write_json(str(path) + '.build.json', manifest)
    Path(str(path) + '.sha256').write_text(
        '%s  %s\n' % (manifest['archive']['sha256'], path.name), encoding='utf-8')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    generate = commands.add_parser('generate')
    generate.add_argument('--packager', choices=('pyinstaller', 'nuitka', 'pack', 'source'), required=True)
    generate.add_argument('--cli', action='store_true')
    generate.add_argument('--debug', action='store_true')
    manifest = commands.add_parser('manifest')
    manifest.add_argument('--package', default='OlivOS-PKG')
    manifest.add_argument('--build-info', default='olivos_build_info.py')
    release = commands.add_parser('release')
    release.add_argument('archives', nargs='+')
    args = parser.parse_args(argv)
    if args.command == 'generate':
        prepare_build_info(args.packager, cli=args.cli, debug=args.debug)
    elif args.command == 'manifest':
        write_manifest(args.package, args.build_info)
    else:
        for path in args.archives:
            release_sidecar(path)


if __name__ == '__main__':
    main()
