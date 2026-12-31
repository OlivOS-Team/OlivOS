"""单一 OlivOS/hook.py 的行为回归：运行时角色、可选依赖容错与打包标志。"""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = ROOT / 'OlivOS' / 'hook.py'

OPTIONAL_EXTEND_MODULES = (
    'gevent',
    'lxml',
    'yaml',
    'openpyxl',
    'httpx',
    'prompt_toolkit',
    'regex',
    'rich',
)

OPTIONAL_BUNDLE_ROOTS = (
    'gevent',
    'lxml',
    'yaml',
    'cryptography',
    'openpyxl',
    'aiohttp',
    'qrcode',
    'certifi',
    'httpx',
    'prompt_toolkit',
    'regex',
    'rich',
)

COLLECTED_STDLIB_MODULES = (
    'smtplib',
    'email',
    '_markupbase',
    'ast',
    'binascii',
    'bz2',
    'calendar',
    'colorsys',
    'configparser',
    'csv',
    'decimal',
    'difflib',
    'fnmatch',
    'glob',
    'gzip',
    'html.entities',
    'html.parser',
    'http.cookiejar',
    'http.cookies',
    'http.server',
    'shlex',
    'statistics',
    'tarfile',
    'urllib.error',
    'urllib.request',
    'xml.dom.minidom',
    'xml.etree.ElementTree',
    'xml.sax.saxutils',
)

REQUIRED_IMPORTS = {
    'os',
    'platform',
    'sys',
    'PIL',
    'sqlite3',
    'pyjson5',
    'win32com.client',
    'winsound',
    'pythoncom',
    'webview',
    'lxml',
    'yaml',
    'cryptography.hazmat.primitives.asymmetric.ed25519',
    'openpyxl',
    'aiohttp',
    'gevent',
    'qrcode',
    'certifi',
    'httpx',
    'prompt_toolkit',
    'regex',
    'rich',
    '_olivos_build_flags',
    *COLLECTED_STDLIB_MODULES,
}


def _run_python(script, *args, timeout=60):
    env = os.environ.copy()
    env.pop('OLIVOS_CLI', None)
    result = subprocess.run(
        [sys.executable, '-c', script, *[str(item) for item in args]],
        capture_output=True,
        env=env,
        text=True,
        timeout=timeout,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_hook_runtime_hook_sets_cli_marker():
    output = _run_python(
        "import os, runpy, sys\n"
        "runpy.run_path(sys.argv[1], run_name='__main__')\n"
        "print(os.environ.get('OLIVOS_CLI', ''))\n",
        HOOK_PATH,
    )
    assert output == '1'


def test_hook_module_import_does_not_set_cli_marker():
    output = _run_python(
        "import os, runpy, sys\n"
        "runpy.run_path(sys.argv[1], run_name='hook_import_test')\n"
        "print(os.environ.get('OLIVOS_CLI', 'unset'))\n",
        HOOK_PATH,
    )
    assert output == 'unset'


def test_hook_import_without_optional_dependencies():
    script = (
        "import importlib.abc, runpy, sys\n"
        "blocked = set(%r)\n"
        "class Blocker(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname.split('.')[0] in blocked:\n"
        "            raise ImportError('blocked: ' + fullname)\n"
        "        return None\n"
        "sys.meta_path.insert(0, Blocker())\n"
        "runpy.run_path(sys.argv[1], run_name='hook_optional_deps_test')\n"
        "print('ok')\n"
    ) % (OPTIONAL_EXTEND_MODULES,)
    assert _run_python(script, HOOK_PATH) == 'ok'


def test_hook_explicit_imports_cover_bundle_dependencies():
    tree = ast.parse(HOOK_PATH.read_text(encoding='utf-8'))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module)
    assert REQUIRED_IMPORTS <= modules


def _run_bundle_hook(tmp_path, *, hide, frozen, meipass):
    flags_dir = tmp_path / 'build_flags'
    flags_dir.mkdir(exist_ok=True)
    if hide is not None:
        (flags_dir / '_olivos_build_flags.py').write_text(
            'HIDE_STDIO = %r\n' % hide, encoding='utf-8')
    script = (
        "import os, platform, runpy, sys\n"
        "import PIL.Image, sqlite3, pyjson5\n"
        # 先加载基础依赖，避免模拟 frozen 时 pywin32 的 pywintypes 误判冻结路径。
        "if platform.system() == 'Windows':\n"
        "    import win32com.client, pythoncom, webview\n"
        "import importlib.abc, importlib.util, types\n"
        "class StubLoader(importlib.abc.Loader):\n"
        "    def create_module(self, spec):\n"
        "        module = types.ModuleType(spec.name)\n"
        "        module.__path__ = []\n"
        "        module.__getattr__ = lambda name: object()\n"
        "        return module\n"
        "    def exec_module(self, module):\n"
        "        pass\n"
        "class StubFinder(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, fullname, path=None, target=None):\n"
        "        if fullname.split('.')[0] in %r:\n"
        "            return importlib.util.spec_from_loader(fullname, StubLoader(), is_package=True)\n"
        "        return None\n"
        "sys.meta_path.insert(0, StubFinder())\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "if sys.argv[3] == '1':\n"
        "    sys.frozen = True\n"
        "if sys.argv[4] == '1':\n"
        "    sys._MEIPASS = os.path.abspath(sys.argv[1])\n"
        "orig_out, orig_err = sys.stdout, sys.stderr\n"
        "runpy.run_path(sys.argv[2], run_name='hook_bundle_test')\n"
        "out, err = sys.stdout, sys.stderr\n"
        "sys.stdout, sys.stderr = orig_out, orig_err\n"
        "replaced_out = int(type(out).__name__ == 'NullOutput' and out is not orig_out)\n"
        "replaced_err = int(type(err).__name__ == 'NullOutput' and err is not orig_err)\n"
        "if replaced_out:\n"
        "    assert out.write('ignored') is None and out.isatty() is False\n"
        "if not replaced_out:\n"
        "    assert out is orig_out and err is orig_err\n"
        "print(replaced_out, replaced_err)\n"
    ) % (OPTIONAL_BUNDLE_ROOTS,)
    output = _run_python(
        script,
        flags_dir,
        HOOK_PATH,
        '1' if frozen else '0',
        '1' if meipass else '0',
    )
    return tuple(int(part) for part in output.split())


@pytest.mark.parametrize('hide,frozen,meipass,replaced', [
    (True, True, True, True),
    (False, True, True, False),
    (True, True, False, False),
    (True, False, False, False),
    (None, True, True, False),
])
def test_hook_replaces_stdio_only_for_hidden_pyinstaller_bundle(tmp_path, hide, frozen, meipass, replaced):
    assert _run_bundle_hook(tmp_path, hide=hide, frozen=frozen, meipass=meipass) == (
        (1, 1) if replaced else (0, 0))
