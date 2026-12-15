# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/
\____/ /_____/___/  _____/  \____/ /____/

@File      :   tools/lint/l10n_check.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   检查 L10N 目录完整性与 getTrans/t 调用覆盖
'''

import ast
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from OlivOS.core.L10N import L10NAPI, L10NDataAPI  # noqa: E402

PLACEHOLDER = re.compile(r'\{(\d+)\}')

# 这些包装函数/转发接口的源文本在运行时才确定，检查器无法静态解析。
DYNAMIC_SOURCE_ALLOWLIST = {
    ('OlivOS/core/boot/bootCLIAPI.py', '_localize_builtin'),
    ('OlivOS/core/boot/bootCLIAPI.py', '_message'),
    ('OlivOS/core/core/accountAPI.py', 'error'),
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


def slots(value):
    return frozenset(PLACEHOLDER.findall(value))


HARDCODED_IGNORE = {
    'OlivOS/core/core/accountMetadataAPI.py',
    'OlivOS/core/core/accountMetadataL10N.py',
    'OlivOS/core/L10N/L10NDataAPI.py',
    'OlivOS/core/info/infoAPI.py',
    'OlivOS/nativeGUI/nativeWinUIAPI.py',
    'OlivOS/nativeGUI/multiLoginUIAPI.py',
}


def hardcoded_candidates():
    '''警告级扫描：列出仍含中文、且未直接包在翻译调用里的 Python 字面量。'''
    candidates = []
    for path in sorted((ROOT / 'OlivOS').rglob('*.py')):
        if '__pycache__' in path.parts or 'thirdPartyModule' in path.parts or 'inlineData' in path.parts:
            continue
        relative = path.relative_to(ROOT).as_posix()
        if relative in HARDCODED_IGNORE:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if (node.body and isinstance(node.body[0], ast.Expr)
                        and isinstance(node.body[0].value, ast.Constant)
                        and isinstance(node.body[0].value.value, str)):
                    docstrings.add(id(node.body[0].value))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in docstrings or not re.search(r'[\u3400-\u9fff]', node.value):
                continue
            # 正则、模板和稳定 ID 不是用户可见文案。
            if any(marker in node.value for marker in ('\\', '^', '$', '#', '={')):
                continue
            candidates.append((relative, node.lineno, node.value[:100]))
    return candidates


def _frontend_dictionary_block(dictionary_text, language):
    marker = "'%s': {" % language
    start = dictionary_text.find(marker)
    if start < 0:
        return None
    start = dictionary_text.find('{', start)
    depth = 0
    end = None
    for idx in range(start, len(dictionary_text)):
        ch = dictionary_text[idx]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                end = idx
                break
    if end is None:
        return None
    body = dictionary_text[start + 1:end]
    entries = {}
    for line in body.splitlines():
        match = re.match(r"\s*'((?:[^'\\]|\\.)*)'\s*:\s*'((?:[^'\\]|\\.)*)',\s*$", line)
        if match:
            entries[match.group(1)] = match.group(2)
    return entries


def frontend_errors():
    '''检查 WebUI 前端词典（zh-CN / en-US 统一键）与静态引用、app.js 键引用一致。'''
    index_path = ROOT / 'OlivOS' / 'webUI' / 'static' / 'index.html'
    dictionary_path = ROOT / 'OlivOS' / 'webUI' / 'static' / 'i18n.js'
    app_path = ROOT / 'OlivOS' / 'webUI' / 'static' / 'app.js'
    try:
        index_text = index_path.read_text(encoding='utf-8')
        dictionary_text = dictionary_path.read_text(encoding='utf-8')
        app_text = app_path.read_text(encoding='utf-8')
    except OSError as error:
        return ['无法读取 WebUI 静态资源: %s' % error]
    dictionaries = {
        language: _frontend_dictionary_block(dictionary_text, language)
        for language in ('zh-CN', 'en-US')
    }
    errors = []
    for language, entries in dictionaries.items():
        if entries is None:
            errors.append('前端词典缺少语言块: %s' % language)
    if errors:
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
    references = {
        html.unescape(value)
        for value in re.findall(
            r'data-i18n(?:-aria-label|-title|-placeholder|-alt)?="([^"]*)"',
            index_text,
        )
    }
    missing = sorted(references - base_keys)
    errors.extend('WebUI 静态文本未在前端词典中: %s' % value for value in missing)
    app_references = set(re.findall(
        r"(?<![A-Za-z0-9_$])t\(\s*'((?:[^'\\]|\\.)*)'", app_text
    )) | set(re.findall(r"\?\.t\(\s*'((?:[^'\\]|\\.)*)'", app_text))
    app_missing = sorted(app_references - base_keys)
    errors.extend('WebUI 脚本文案未在前端词典中: %s' % value for value in app_missing)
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
                if value and re.search(r'[㐀-鿿]', value):
                    if 'data-i18n-' + name not in values:
                        self.candidates.append((self.getpos()[0], '%s=%s' % (name, value)))

        def handle_endtag(self, _tag):
            if self.stack:
                self.stack.pop()

        def handle_data(self, data):
            text = data.strip()
            if not text or not re.search(r'[㐀-鿿]', text):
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


def catalog_errors():
    errors = []
    languages = L10NAPI.available_languages()
    if not languages:
        return ['没有可用的语言目录']
    base = languages[0]
    base_keys = set(L10NDataAPI.dictL10NSTR[base])
    for language in languages:
        keys = set(L10NDataAPI.dictL10NSTR[language])
        missing = sorted(base_keys - keys)
        extra = sorted(keys - base_keys)
        if missing:
            errors.append('%s 缺少键: %s' % (language, ', '.join(missing)))
        if extra:
            errors.append('%s 存在多余键: %s' % (language, ', '.join(extra)))
        for key, value in L10NDataAPI.dictL10NSTR[language].items():
            if key in L10NDataAPI.dictL10NSTR[base]:
                expected = slots(L10NDataAPI.dictL10NSTR[base][key])
                actual = slots(value)
                if actual != expected:
                    errors.append('%s/%s 占位符不一致: %s != %s' % (
                        language, key, sorted(actual), sorted(expected)))
    default_values = {}
    for key, value in L10NDataAPI.dictL10NSTR[L10NDataAPI.flagL10NSelectionDefault].items():
        if value in default_values:
            errors.append('默认语言源文本重复: %s / %s' % (default_values[value], key))
        else:
            default_values[value] = key
    return errors


def source_errors():
    errors = []
    warnings = []
    values = set(L10NDataAPI.dictL10NSTR[L10NDataAPI.flagL10NSelectionDefault].values())
    for path in sorted((ROOT / 'OlivOS').rglob('*.py')):
        if '__pycache__' in path.parts or 'thirdPartyModule' in path.parts or 'inlineData' in path.parts:
            continue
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
            candidates = [
                item for item in functions
                if item[0] <= lineno <= item[1]
            ]
            if not candidates:
                return '<module>'
            return min(candidates, key=lambda item: item[1] - item[0])[2]

        relative = path.relative_to(ROOT).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            name = function.attr if isinstance(function, ast.Attribute) else (
                function.id if isinstance(function, ast.Name) else '')
            if name not in ('getTrans', 'getTransByL10N', 't'):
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
            if node.args[0].value not in values:
                errors.append('%s:%s 未在目录中: %s' % (
                    relative, node.lineno, node.args[0].value))
    return errors, warnings


def main():
    # Windows CI 的管道默认使用 cp1252；强制 UTF-8，避免中文检查结果编码失败。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    errors = catalog_errors()
    errors.extend(frontend_errors())
    source_errors_list, warnings = source_errors()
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
    languages = ', '.join(L10NAPI.available_languages())
    print('L10N 检查通过：%s，%d 条目录项' % (
        languages, len(L10NDataAPI.dictL10NSTR[L10NDataAPI.flagL10NSelectionDefault])))
    if '--hardcoded' in sys.argv:
        candidates = hardcoded_candidates()
        print('硬编码扫描（警告）：%d 处未接入翻译调用的候选字面量' % len(candidates))
        for relative, lineno, value in candidates[:50]:
            print(' - %s:%s %r' % (relative, lineno, value))
        if len(candidates) > 50:
            print(' - ... 其余 %d 处省略' % (len(candidates) - 50))
        frontend = frontend_hardcoded_candidates()
        print('WebUI 硬编码扫描（警告）：%d 处未标注 data-i18n 的文本' % len(frontend))
        for lineno, value in frontend[:50]:
            print(' - OlivOS/webUI/static/index.html:%s %r' % (lineno, value))
        if len(frontend) > 50:
            print(' - ... 其余 %d 处省略' % (len(frontend) - 50))
    return 0


if __name__ == '__main__':
    sys.exit(main())
