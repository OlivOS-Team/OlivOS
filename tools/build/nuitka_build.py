import math
import os
import shutil
import subprocess
import sys
import site
import time
from collections import namedtuple
from pathlib import Path

cli_mode = '--cli' in sys.argv[1:]

GIB = 1024 ** 3
RESERVED_MEMORY = 3 * GIB
PER_JOB_MEMORY_LOW = 5 * GIB
PER_JOB_MEMORY = 7 * GIB
MEMORY_FAILURE_CODES = (-9, 137)
MEMORY_FAILURE_MARKERS = (
    'killed',
    'out of memory',
    'cannot allocate memory',
    'memoryerror',
    'error 137',
    'exit status 137',
)
MAX_ATTEMPTS = 3
INCOMPLETE_BUILD_DIRS = (
    'dist/main.build',
    'dist/main.dist',
    'dist/main.onefile-build',
)

BuildPlan = namedtuple('BuildPlan', 'jobs low_memory source memory_bytes processors')

excludeList = [
    'pip',
    'setuptools',
    'wheel',
    'nuitka',
    'pyinstaller',
    'webview'
]

includeList = [
    'tkinter',
    'tzdata',  # zoneinfo 运行时动态导入各地区的数据包。
]

# macOS 单文件是 CLI/WebUI，不包含 Windows 原生界面及其在 macOS 上的 PyObjC 后端。
MACOS_NATIVE_GUI_PACKAGES = (
    'webview', 'pystray',
    'objc', 'PyObjCTools', 'AppKit', 'Cocoa', 'CoreFoundation', 'Foundation',
    'Quartz', 'JavaScriptCore', 'WebKit', 'Security', 'UniformTypeIdentifiers',
)


def read_int(path):
    try:
        return int(Path(path).read_text(encoding='ascii').strip())
    except (OSError, ValueError):
        return None


def read_text(path):
    try:
        return Path(path).read_text(encoding='ascii').strip()
    except OSError:
        return None


def cgroup_memory_limit(root='/sys/fs/cgroup'):
    """读取容器内存上限；cgroup v2 优先，回退 v1。"""
    text = read_text(Path(root) / 'memory.max')
    if text and text != 'max':
        try:
            return int(text)
        except ValueError:
            pass
    value = read_int(Path(root) / 'memory' / 'memory.limit_in_bytes')
    # v1 用接近 2^63 的值表示“不限制”。
    if value is not None and value < 1 << 60:
        return value
    return None


def cgroup_cpu_limit(root='/sys/fs/cgroup'):
    """读取容器 CPU 配额并向上取整；没有配额时返回 None。"""
    text = read_text(Path(root) / 'cpu.max')
    if text:
        parts = text.split()
        if len(parts) == 2 and parts[0] != 'max':
            try:
                quota, period = int(parts[0]), int(parts[1])
            except ValueError:
                quota = period = 0
            if quota > 0 and period > 0:
                return max(1, int(math.ceil(quota / float(period))))
    quota = read_int(Path(root) / 'cpu' / 'cpu.cfs_quota_us')
    period = read_int(Path(root) / 'cpu' / 'cpu.cfs_period_us')
    if quota is not None and period is not None and quota > 0 and period > 0:
        return max(1, int(math.ceil(quota / float(period))))
    return None


def cgroup_oom_kills(root='/sys/fs/cgroup'):
    """读取 cgroup 的 oom_kill 计数，用于识别被内核杀掉的编译子进程。"""
    for path in (Path(root) / 'memory.events',
                 Path(root) / 'memory' / 'memory.oom_control'):
        text = read_text(path)
        if not text:
            continue
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == 'oom_kill':
                try:
                    return int(parts[1])
                except ValueError:
                    return None
    return None


def available_processors():
    if hasattr(os, 'sched_getaffinity'):
        try:
            return max(1, len(os.sched_getaffinity(0)))
        except OSError:
            pass
    return max(1, os.cpu_count() or 1)


def system_memory_limit():
    value = cgroup_memory_limit()
    if value:
        return value
    text = read_text('/proc/meminfo')
    if text:
        for line in text.splitlines():
            if line.startswith('MemTotal:'):
                try:
                    return int(line.split()[1]) * 1024
                except (IndexError, ValueError):
                    break
    try:
        import psutil
        return int(psutil.virtual_memory().total)
    except Exception:
        return 0


def low_memory_enabled():
    value = os.environ.get('OLIVOS_NUITKA_LOW_MEMORY')
    if value is None:
        # Linux 托管 runner 内存有限，默认启用低内存模式；Windows 保持原有行为。
        return os.name != 'nt'
    return value.strip().lower() not in ('0', 'false', 'no', 'off')


def choose_jobs(memory_bytes, processors, low_memory):
    """按内存预算和 CPU 配额选择并行度，保证至少 1 个编译进程。"""
    per_job = PER_JOB_MEMORY_LOW if low_memory else PER_JOB_MEMORY
    if memory_bytes <= 0:
        # 读不到内存上限时保守取 2，避免在未知规格的 runner 上直接 OOM。
        return min(max(1, processors), 2)
    usable = max(0, memory_bytes - RESERVED_MEMORY)
    jobs = usable // per_job
    return max(1, min(max(1, processors), int(jobs)))


def resolve_build_plan():
    explicit = os.environ.get('OLIVOS_NUITKA_JOBS', '').strip()
    low_memory = low_memory_enabled()
    if explicit:
        try:
            jobs = int(explicit)
        except ValueError:
            jobs = 0
        if jobs > 0:
            return BuildPlan(jobs, low_memory, 'env', None, None)
    memory = system_memory_limit()
    processors = cgroup_cpu_limit() or available_processors()
    return BuildPlan(choose_jobs(memory, processors, low_memory),
                     low_memory, 'auto', memory, processors)


def log_build_plan(plan):
    if plan.memory_bytes:
        memory = '%.1fGiB' % (plan.memory_bytes / float(GIB))
    else:
        memory = 'unknown'
    processors = plan.processors if plan.processors else 'explicit'
    print('[nuitka] build plan: jobs=%d source=%s low-memory=%s memory=%s cpu=%s'
          % (plan.jobs, plan.source, 'on' if plan.low_memory else 'off',
             memory, processors), flush=True)


def ccache_path():
    return shutil.which('ccache')


def ccache_environment():
    env = os.environ.copy()
    path = ccache_path()
    if not path:
        if os.name == 'nt':
            print('[nuitka] ccache not used on Windows; Nuitka uses clcache for MSVC', flush=True)
        else:
            print('[nuitka] ccache not found; compile object cache is disabled', flush=True)
        return env, None
    env.setdefault('CCACHE_DIR', str(Path.home() / '.ccache'))
    env.setdefault('CCACHE_BASEDIR', str(Path.cwd()))
    env.setdefault('CCACHE_MAXSIZE', '2G')
    env.setdefault('CCACHE_COMPILERCHECK', 'content')
    print('[nuitka] ccache: %s dir=%s' % (path, env['CCACHE_DIR']), flush=True)
    return env, path


def print_ccache_stats(path, env):
    if not path:
        return
    try:
        result = subprocess.run(
            [path, '--show-stats'],
            env=env,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
        )
    except OSError:
        return
    print('[nuitka] ccache stats:', flush=True)
    print((result.stdout or '').rstrip(), flush=True)


def run_nuitka(cmd, env):
    print('[nuitka] running: %s' % ' '.join(cmd), flush=True)
    started = time.monotonic()
    tail = []
    process = subprocess.Popen(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        bufsize=1,
    )
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end='', flush=True)
        tail.append(line.lower())
        if len(tail) > 80:
            tail.pop(0)
    code = process.wait()
    elapsed = time.monotonic() - started
    print('[nuitka] attempt finished: code=%d elapsed=%.1fs' % (code, elapsed), flush=True)
    return code, ''.join(tail), elapsed


def is_memory_failure(code, tail):
    if code == 0:
        return False
    if code in MEMORY_FAILURE_CODES:
        return True
    tail = tail.lower()
    return any(marker in tail for marker in MEMORY_FAILURE_MARKERS)


def set_jobs_option(cmd, jobs):
    option = '--jobs=%d' % jobs
    for index, value in enumerate(cmd):
        if value.startswith('--jobs='):
            cmd[index] = option
            return
    add_option(cmd, option)


def add_option(cmd, option):
    if option in cmd:
        return
    try:
        index = cmd.index('main.py')
    except ValueError:
        index = len(cmd)
    cmd.insert(index, option)


def clean_incomplete_outputs():
    for path in INCOMPLETE_BUILD_DIRS:
        shutil.rmtree(path, ignore_errors=True)


def run_build_with_retry(cmd, env, jobs):
    """内存不足时降低 --jobs 重试；ccache 会让重试只补未编译的模块。"""
    attempt = 0
    while attempt < MAX_ATTEMPTS:
        attempt += 1
        oom_before = cgroup_oom_kills()
        code, tail, elapsed = run_nuitka(cmd, env)
        oom_after = cgroup_oom_kills()
        oom_killed = (oom_before is not None and oom_after is not None
                      and oom_after > oom_before)
        if code == 0:
            return 0
        memory_failure = is_memory_failure(code, tail) or oom_killed
        if oom_killed:
            print('[nuitka] cgroup oom_kill increased from %d to %d'
                  % (oom_before, oom_after), flush=True)
        if not memory_failure:
            return code
        if attempt >= MAX_ATTEMPTS:
            return code
        next_jobs = max(1, jobs - 1)
        if next_jobs == jobs:
            return code
        if attempt >= 2:
            # 第二次仍失败时清理半成品，避免 SCons 状态卡死；ccache 仍然有效。
            print('[nuitka] cleaning incomplete build outputs before retry', flush=True)
            clean_incomplete_outputs()
        jobs = next_jobs
        set_jobs_option(cmd, jobs)
        add_option(cmd, '--low-memory')
        print('[nuitka] memory failure after %.1fs; retrying with jobs=%d'
              % (elapsed, jobs), flush=True)
    return 1


def get_all_site_packages():
    packages = []

    for site_dir in site.getsitepackages():
        site_path = Path(site_dir)
        if site_path.exists():
            for item in site_path.iterdir():
                if item.name in ['__pycache__', '.dist-info', '.egg-info', '.pth']:
                    continue
                if item.is_dir():
                    init_file = item / "__init__.py"
                    if init_file.exists():
                        packages.append(item.name)
                    elif item.suffix == '.py':
                        packages.append(item.stem)

    return packages


def build_command(plan, packages):
    cmd = [
        sys.executable,
        "-m",
        "nuitka",
    ]
    cmd.extend([
        "--standalone",
        "--onefile",
        "--output-dir=./dist",
        "--output-filename=OlivOS",
        "--windows-icon-from-ico=./resource/favoricon.ico",
        "--windows-console-mode=%s" % ("force" if cli_mode else "attach"),
        "--assume-yes-for-downloads",
        "--follow-imports",
        "--follow-stdlib",
        "--include-module=olivos_booter",
        "--enable-plugin=tk-inter",
        "--enable-plugin=pywebview",
        "--include-package-data=pytz",
        "--include-package-data=tzdata",
        "--include-distribution-metadata=APScheduler",
        "--include-distribution-metadata=pytz",
        "--include-distribution-metadata=six",
        "--include-distribution-metadata=setuptools",
        "--include-distribution-metadata=tzlocal",
        "--include-distribution-metadata=tzdata",
        "--report=./nuitka-report.xml",
        "--show-scons",
        "--show-progress"
    ])
    if plan.low_memory:
        cmd.append('--low-memory')
    cmd.append('--jobs=%d' % plan.jobs)
    if cli_mode:
        # CLI 产物运行时由 main.py 读取该标记，默认追加 --no-gui。
        cmd.append('--force-runtime-environment-variable=OLIVOS_CLI=1')
    macos_exclusions = MACOS_NATIVE_GUI_PACKAGES if sys.platform == 'darwin' else ()
    # 除了跳过强制打包，也禁止间接导入；Foundation 要求 .app，与单文件布局不兼容。
    cmd.extend('--nofollow-import-to=%s' % pkg for pkg in macos_exclusions)
    for pkg in dict.fromkeys(packages):
        if pkg.lower() not in excludeList and pkg not in macos_exclusions:
            print("Hit %s" % pkg)
            cmd.extend(["--include-package=%s" % pkg])
        else:
            print("Skip %s" % pkg)
    cmd.extend([
        "main.py"
    ])
    return cmd


def build_with_site_packages():
    print("Scan site-packages Path...")
    print("Exclude List %s" % excludeList)
    print("Include List %s" % includeList)
    packages = get_all_site_packages()
    print("Found %d :" % len(packages))
    packages.extend(includeList)
    plan = resolve_build_plan()
    log_build_plan(plan)
    cmd = build_command(plan, packages)
    env, ccache = ccache_environment()
    print("\nbuild...", flush=True)
    code = run_build_with_retry(cmd, env, plan.jobs)
    print_ccache_stats(ccache, env)
    if code != 0:
        raise subprocess.CalledProcessError(code, cmd)


if __name__ == '__main__':
    build_with_site_packages()
