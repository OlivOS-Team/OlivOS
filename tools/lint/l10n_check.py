# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tools/lint/l10n_check.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   无运行依赖静态检查 L10N 目录完整性、调用契约与前后端一致性
'''

import ast
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
L10N_DATA_PATH = ROOT / 'OlivOS' / 'core' / 'L10N' / 'L10NDataAPI.py'

PLACEHOLDER = re.compile(r'\{([A-Za-z0-9_]+)\}')
NUMERIC_PLACEHOLDER = re.compile(r'\{(\d+)\}')
PRINTF_PLACEHOLDER = re.compile(r'%(?:\([^)]+\))?[#0\- +]?(?:\d+)?(?:\.\d+)?[sdif]')
CJK_RE = re.compile(r'[\u3400-\u9fff]')

# 这些包装函数/转发接口的源文本在运行时才确定，检查器无法静态解析。
DYNAMIC_SOURCE_ALLOWLIST = {
    ('OlivOS/core/boot/bootCLIAPI.py', '_localize_builtin'),
    ('OlivOS/core/boot/bootCLIAPI.py', '_message'),
    ('OlivOS/core/core/accountAPI.py', 'error'),
    ('OlivOS/core/core/metadataAPI.py', 'getTextByMetaTableFormat'),
    ('OlivOS/core/L10N/L10NAPI.py', 'raw_t'),
    ('OlivOS/core/L10N/L10NAPI.py', 't'),
    ('OlivOS/core/L10N/L10NAPI.py', 'getTrans'),
    ('OlivOS/adapter/qqGuild/qqGuildv2QrBindAPI.py', '_status_text'),
    ('OlivOS/adapter/qqGuild/qqGuildv2SDKMarkdown.py', '_format_markdown_image_api_failure'),
    ('OlivOS/adapter/qqGuild/qqGuildv2SDKResource.py', '_log_qq_upload'),
    ('OlivOS/nativeGUI/nativeWinUIAPI.py', 'menu_label'),
    ('OlivOS/nativeGUI/nativeWinUIAPI.py', 'getMenu'),
    ('OlivOS/nativeGUI/nativeWinUIAPI.py', 'get_window_title'),
    ('OlivOS/libBooter/libAstralQsignEXEModelAPI.py', 'sendLog'),
    ('OlivOS/libBooter/libAstralQsignEXEModelAPI.py', 'sendLogSim'),
}

# 允许在 zh-CN 目录中不含汉字的纯符号/品牌项
ZH_NO_CJK_ALLOWLIST = {
    '、',
}

# 硬编码中文扫描跳过文件（均为数据 ID / 词典 / 版本定义）
HARDCODED_IGNORE = {
    'OlivOS/core/core/accountMetadataAPI.py',
    'OlivOS/core/core/accountMetadataL10N.py',
    'OlivOS/core/L10N/L10NDataAPI.py',
    'OlivOS/core/info/infoAPI.py',
}

# 允许保留的内部/协议日志或兼容英文异常
ENGLISH_HARDCODED_IGNORE = {
    ('OlivOS/core/boot/bootAPI.py', 'Concurrent Entity.start() is not supported: language state is process-wide'),
    ('OlivOS/core/core/API.py', 'PyThreadState_SetAsyncExc failed'),
    ('OlivOS/core/core/statisticsAPI.py', 'connections unavailable'),
    ('OlivOS/core/L10N/L10NAPI.py', 'unexpected keyword argument: %s'),
}

L10N_FUNC_NAMES = ('getTrans', 'getTransByL10N', 't', 'raw_t')


def load_catalog():
    '''纯 AST 读取 L10NDataAPI.py，避免依赖 GUI/webview 运行库。'''
    tree = ast.parse(L10N_DATA_PATH.read_text(encoding='utf-8'))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in (
                    'dictL10NSTR',
                    'flagL10NSelectionDefault',
                ):
                    values[target.id] = ast.literal_eval(node.value)
    if 'dictL10NSTR' not in values or 'flagL10NSelectionDefault' not in values:
        raise RuntimeError('无法从 L10NDataAPI.py 解析 dictL10NSTR / flagL10NSelectionDefault')
    return values['dictL10NSTR'], values['flagL10NSelectionDefault']


def slots(value):
    cleaned = value.replace('{{', '').replace('}}', '')
    return frozenset(PLACEHOLDER.findall(cleaned))


def numeric_arg_count(value):
    cleaned = value.replace('{{', '').replace('}}', '')
    nums = [int(x) for x in NUMERIC_PLACEHOLDER.findall(cleaned)]
    return (max(nums) + 1) if nums else 0


def _iter_python_files():
    for path in sorted((ROOT / 'OlivOS').rglob('*.py')):
        if '__pycache__' in path.parts or 'thirdPartyModule' in path.parts or 'inlineData' in path.parts:
            continue
        yield path


def _collect_docstrings(tree):
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                docstrings.add(id(node.body[0].value))
    return docstrings


def _is_l10n_call(node):
    if not isinstance(node, ast.Call):
        return False
    function = node.func
    name = function.attr if isinstance(function, ast.Attribute) else (
        function.id if isinstance(function, ast.Name) else '')
    return name in L10N_FUNC_NAMES


def _str_literal_preview(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return ''.join(
            part.value if isinstance(part, ast.Constant) and isinstance(part.value, str) else '{...}'
            for part in node.values
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        return _str_literal_preview(node.left)
    return None


def hardcoded_candidates():
    '''警告级扫描：列出仍含中文且未包在翻译调用里的 Python 字面量。'''
    candidates = []
    for path in _iter_python_files():
        relative = path.relative_to(ROOT).as_posix()
        if relative in HARDCODED_IGNORE:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        docstrings = _collect_docstrings(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in docstrings or not CJK_RE.search(node.value):
                continue
            if any(marker in node.value for marker in ('\\', '^', '$', '#', '={')):
                continue
            candidates.append((relative, node.lineno, node.value[:100]))
    return candidates


def hardcoded_english_candidates():
    '''警告级扫描：列出未接入翻译调用的英文日志、异常与告警字面量。'''
    candidates = []
    for path in _iter_python_files():
        relative = path.relative_to(ROOT).as_posix()
        if relative in HARDCODED_IGNORE:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            entries = []
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                func = node.exc.func
                name = func.attr if isinstance(func, ast.Attribute) else (
                    func.id if isinstance(func, ast.Name) else '')
                for arg in node.exc.args:
                    entries.append((f'raise {name}', arg))
            elif isinstance(node, ast.Call):
                func = node.func
                name = func.attr if isinstance(func, ast.Attribute) else (
                    func.id if isinstance(func, ast.Name) else '')
                owner = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ''
                if name == 'log' and len(node.args) >= 2:
                    entries.append(('log', node.args[1]))
                elif name in ('ValueError', 'RuntimeError') and node.args:
                    entries.append((name, node.args[0]))
                elif name in ('warning', 'warn', 'error', 'info', 'critical') and 'log' in owner.lower():
                    for arg in node.args:
                        entries.append((f'{owner}.{name}', arg))
                elif name == 'append' and any(tag in owner.lower() for tag in ('warn', 'err')):
                    for arg in node.args:
                        entries.append((f'{owner}.append', arg))
            for label, target_arg in entries:
                if target_arg is None or _is_l10n_call(target_arg):
                    continue
                preview = _str_literal_preview(target_arg)
                if not preview or CJK_RE.search(preview) or not re.search(r'[A-Za-z]{2,}\s+[A-Za-z]{2,}', preview):
                    continue
                if (relative, preview) in ENGLISH_HARDCODED_IGNORE:
                    continue
                candidates.append((relative, node.lineno, f'{label}: {preview[:100]}'))
    return sorted(set(candidates))


def _frontend_dictionary_block(dictionary_text, language):
    marker = "'%s': {" % language
    start = dictionary_text.find(marker)
    if start < 0:
        return None, []
    start = dictionary_text.find('{', start)
    depth = 0
    end = None
    in_str = None
    escaped = False
    for idx in range(start, len(dictionary_text)):
        ch = dictionary_text[idx]
        if in_str:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == in_str:
                in_str = None
            continue
        if ch in ("'", '"'):
            in_str = ch
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                end = idx
                break
    if end is None:
        return None, []
    body = dictionary_text[start + 1:end]
    entries = {}
    duplicates = []
    for line in body.splitlines():
        match = re.match(r"\s*'((?:[^'\\]|\\.)*)'\s*:\s*'((?:[^'\\]|\\.)*)',\s*$", line)
        if match:
            key, val = match.group(1), match.group(2)
            if key in entries:
                duplicates.append(key)
            entries[key] = val
    return entries, duplicates


def frontend_errors():
    '''检查 WebUI 前端词典、静态引用、全部 JS/主题脚本与 theme.json 一致性。'''
    static_dir = ROOT / 'OlivOS' / 'webUI' / 'static'
    themes_dir = ROOT / 'OlivOS' / 'webUI' / 'themes'
    index_path = static_dir / 'index.html'
    dictionary_path = static_dir / 'i18n.js'
    app_path = static_dir / 'app.js'
    theme_js_path = static_dir / 'theme.js'
    try:
        index_text = index_path.read_text(encoding='utf-8')
        dictionary_text = dictionary_path.read_text(encoding='utf-8')
        app_text = app_path.read_text(encoding='utf-8')
        theme_js_text = theme_js_path.read_text(encoding='utf-8')
    except OSError as error:
        return ['无法读取 WebUI 静态资源: %s' % error]
    dictionaries = {}
    errors = []
    for language in ('zh-CN', 'en-US'):
        entries, duplicates = _frontend_dictionary_block(dictionary_text, language)
        if entries is None:
            errors.append('前端词典缺少语言块: %s' % language)
            continue
        if duplicates:
            errors.append('前端词典 %s 存在重复键: %s' % (language, ', '.join(sorted(set(duplicates)))))
        dictionaries[language] = entries
    if len(dictionaries) != 2:
        return errors
    base_keys = set(dictionaries['zh-CN'])
    for language in ('zh-CN', 'en-US'):
        keys = set(dictionaries[language])
        missing = sorted(base_keys - keys)
        extra = sorted(keys - base_keys)
        if missing:
            errors.append('前端词典 %s 缺少键: %s' % (language, ', '.join(missing[:20])))
        if extra:
            errors.append('前端词典 %s 存在多余键: %s' % (language, ', '.join(extra[:20])))
        for key in sorted(base_keys & keys):
            expected = slots(dictionaries['zh-CN'][key])
            actual = slots(dictionaries[language][key])
            if actual != expected:
                errors.append('前端词典 %s/%s 占位符不一致: %s != %s' % (
                    language, key, sorted(actual), sorted(expected)))
            if language == 'en-US' and CJK_RE.search(dictionaries[language][key]):
                errors.append('前端词典 en-US/%s 包含中文: %s' % (key, dictionaries[language][key]))
    references = {
        html.unescape(value)
        for value in re.findall(
            r'data-i18n(?:-aria-label|-title|-placeholder|-alt)?="([^"]*)"',
            index_text,
        )
    }
    missing = sorted(references - base_keys)
    errors.extend('WebUI 静态文本未在前端词典中: %s' % value for value in missing)

    js_files = [('OlivOS/webUI/static/app.js', app_text), ('OlivOS/webUI/static/theme.js', theme_js_text)]
    if themes_dir.is_dir():
        for theme_script in sorted(themes_dir.rglob('*.js')):
            js_files.append((theme_script.relative_to(ROOT).as_posix(), theme_script.read_text(encoding='utf-8')))

    for rel, content in js_files:
        refs = (
            set(re.findall(r"(?<![A-Za-z0-9_$])t\(\s*'((?:[^'\\]|\\.)*)'", content))
            | set(re.findall(r"\?\.t\(\s*'((?:[^'\\]|\\.)*)'", content))
            | set(re.findall(r"OlivOSI18N\.t\(\s*'((?:[^'\\]|\\.)*)'", content))
            | set(re.findall(r"dataset\.i18n\s*=\s*'((?:[^'\\]|\\.)*)'", content))
            | set(re.findall(r'dataset\.i18n\s*=\s*"((?:[^"\\]|\\.)*)"', content))
        )
        # theme.js 的 t(source) 仅用于回退，其余均须命中前端词典。
        if rel == 'OlivOS/webUI/static/theme.js':
            refs = (
                set(re.findall(r"OlivOSI18N\.t\(\s*'((?:[^'\\]|\\.)*)'", content))
                | set(re.findall(r"dataset\.i18n\s*=\s*'((?:[^'\\]|\\.)*)'", content))
            )
        for value in sorted(refs - base_keys):
            errors.append('%s 文案键未在前端词典中: %s' % (rel, value))

    if themes_dir.is_dir():
        for manifest_path in sorted(themes_dir.rglob('theme.json')):
            rel = manifest_path.relative_to(ROOT).as_posix()
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError) as error:
                errors.append('%s 无法解析: %s' % (rel, error))
                continue
            for field in ('name', 'description'):
                localized = manifest.get(field)
                if not isinstance(localized, dict):
                    errors.append('%s 缺少双语对象字段: %s' % (rel, field))
                    continue
                for lang in ('zh-CN', 'en-US'):
                    if not isinstance(localized.get(lang), str) or not localized.get(lang).strip():
                        errors.append('%s 字段 %s 缺少 %s 文本' % (rel, field, lang))
    return errors


def frontend_hardcoded_candidates():
    '''警告级扫描：列出 index.html 中未标注 data-i18n 的中文文本或属性。'''
    from html.parser import HTMLParser

    class Scanner(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack = []
            self.candidates = []

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            self.stack.append(values)
            if tag in ('script', 'style'):
                return
            if ('data-theme-toggle' in values or 'data-theme-label' in values
                    or 'data-language-label' in values):
                return
            for name in ('aria-label', 'title', 'placeholder', 'alt'):
                value = values.get(name)
                if value and re.search(r'[\u3400-\u9fff]', value):
                    if 'data-i18n-' + name not in values:
                        self.candidates.append((self.getpos()[0], '%s=%s' % (name, value)))

        def handle_endtag(self, _tag):
            if self.stack:
                self.stack.pop()

        def handle_data(self, data):
            text = data.strip()
            if not text or not re.search(r'[\u3400-\u9fff]', text):
                return
            if any('data-i18n' in attrs or 'data-theme-label' in attrs
                   or 'data-language-label' in attrs for attrs in self.stack):
                return
            self.candidates.append((self.getpos()[0], text))

    path = ROOT / 'OlivOS' / 'webUI' / 'static' / 'index.html'
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return []
    scanner = Scanner()
    scanner.feed(text)
    return scanner.candidates


def catalog_errors(dictionaries, default_language):
    errors = []
    languages = list(dictionaries.keys())
    if not languages:
        return ['没有可用的语言目录']
    base = default_language if default_language in dictionaries else languages[0]
    base_keys = set(dictionaries[base])
    for language in languages:
        keys = set(dictionaries[language])
        missing = sorted(base_keys - keys)
        extra = sorted(keys - base_keys)
        if missing:
            errors.append('%s 缺少键: %s' % (language, ', '.join(missing)))
        if extra:
            errors.append('%s 存在多余键: %s' % (language, ', '.join(extra)))
        for key, value in dictionaries[language].items():
            if PRINTF_PLACEHOLDER.search(value):
                errors.append('%s/%s 仍包含旧式 printf 占位符: %s' % (language, key, value))
            if language == default_language and CJK_RE.search(value):
                errors.append('%s/%s 默认英文源包含中文: %s' % (language, key, value))
            if language == 'zh-CN' and not CJK_RE.search(value) and value not in ZH_NO_CJK_ALLOWLIST:
                if re.search(r'[A-Za-z]{2,}\s+[A-Za-z]{2,}', value):
                    errors.append('%s/%s 疑似未翻译英文: %s' % (language, key, value))
            if key in dictionaries[base]:
                expected = slots(dictionaries[base][key])
                actual = slots(value)
                if actual != expected:
                    errors.append('%s/%s 占位符不一致: %s != %s' % (
                        language, key, sorted(actual), sorted(expected)))
    default_values = {}
    for key, value in dictionaries[default_language].items():
        if value in default_values:
            errors.append('默认语言源文本重复: %s / %s' % (default_values[value], key))
        else:
            default_values[value] = key
    return errors


def source_errors(dictionaries, default_language):
    errors = []
    warnings = []
    values = set(dictionaries[default_language].values())
    for path in _iter_python_files():
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError as error:
            errors.append('%s: 无法解析: %s' % (path, error))
            continue
        functions = [
            (node.lineno, node.end_lineno, node.name)
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]

        def enclosing_function(lineno):
            candidates = [item for item in functions if item[0] <= lineno <= item[1]]
            if not candidates:
                return '<module>'
            return min(candidates, key=lambda item: item[1] - item[0])[2]

        relative = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == 'format' and _is_l10n_call(node.func.value)):
                errors.append('%s:%s 禁止在翻译调用后链式 .format()，请直接传参' % (relative, node.lineno))
            if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod)
                    and _is_l10n_call(node.left)):
                errors.append('%s:%s 禁止对翻译调用使用 %% 格式化，请改用 {0} 传参' % (relative, node.lineno))
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            name = function.attr if isinstance(function, ast.Attribute) else (
                function.id if isinstance(function, ast.Name) else '')
            if name not in L10N_FUNC_NAMES:
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                function_name = enclosing_function(node.lineno)
                if (relative, function_name) in DYNAMIC_SOURCE_ALLOWLIST:
                    warnings.append('%s:%s 动态翻译源已登记: %s' % (
                        relative, node.lineno, function_name))
                else:
                    errors.append('%s:%s 动态翻译源未登记，无法校验: %s' % (
                        relative, node.lineno, function_name))
                continue
            source_text = node.args[0].value
            if source_text not in values:
                errors.append('%s:%s 未在目录中: %s' % (
                    relative, node.lineno, source_text))
                continue
            if name == 't':
                expected_count = numeric_arg_count(source_text)
                given_args = node.args[1:]
                if not any(isinstance(arg, ast.Starred) for arg in given_args) and len(given_args) != expected_count:
                    errors.append('%s:%s 占位符参数数量不匹配（期望 %d，实际 %d）: %s' % (
                        relative, node.lineno, expected_count, len(given_args), source_text))
    return errors, warnings


def main():
    # Windows CI 的管道默认使用 cp1252；强制 UTF-8，避免中文检查结果编码失败。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    dictionaries, default_language = load_catalog()
    errors = catalog_errors(dictionaries, default_language)
    errors.extend(frontend_errors())
    source_errors_list, warnings = source_errors(dictionaries, default_language)
    errors.extend(source_errors_list)
    if warnings:
        print('L10N 检查警告：')
        for warning in warnings:
            print(' -', warning)
    if errors:
        print('L10N 检查失败：')
        for error in errors:
            print(' -', error)
        return 1
    languages = ', '.join(dictionaries.keys())
    print('L10N 检查通过：%s，%d 条目录项' % (
        languages, len(dictionaries[default_language])))
    if '--hardcoded' in sys.argv:
        candidates = hardcoded_candidates()
        print('硬编码扫描（警告）：%d 处未接入翻译调用的中文候选字面量' % len(candidates))
        for relative, lineno, value in candidates[:50]:
            print(' - %s:%s %r' % (relative, lineno, value))
        if len(candidates) > 50:
            print(' - ... 其余 %d 处省略' % (len(candidates) - 50))
        eng_candidates = hardcoded_english_candidates()
        print('英文硬编码扫描（警告）：%d 处未接入翻译调用的日志/异常' % len(eng_candidates))
        for relative, lineno, value in eng_candidates[:50]:
            print(' - %s:%s %r' % (relative, lineno, value))
        if len(eng_candidates) > 50:
            print(' - ... 其余 %d 处省略' % (len(eng_candidates) - 50))
        frontend = frontend_hardcoded_candidates()
        print('WebUI 硬编码扫描（警告）：%d 处未标注 data-i18n 的文本' % len(frontend))
        for lineno, value in frontend[:50]:
            print(' - OlivOS/webUI/static/index.html:%s %r' % (lineno, value))
        if len(frontend) > 50:
            print(' - ... 其余 %d 处省略' % (len(frontend) - 50))
    return 0


if __name__ == '__main__':
    sys.exit(main())
