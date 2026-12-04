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
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from OlivOS.core.L10N import L10NAPI, L10NDataAPI  # noqa: E402

PLACEHOLDER = re.compile(r'\{(\d+)\}')

# 这些包装函数/转发接口的源文本在运行时才确定，检查器无法静态解析。
DYNAMIC_SOURCE_ALLOWLIST = {
    ('OlivOS/core/boot/bootCLIAPI.py', '_message'),
    ('OlivOS/core/core/accountAPI.py', 'error'),
    ('OlivOS/core/L10N/L10NAPI.py', 't'),
    ('OlivOS/core/L10N/L10NAPI.py', 'getTrans'),
    ('OlivOS/adapter/qqGuild/qqGuildv2QrBindAPI.py', '_status_text'),
    ('OlivOS/adapter/qqGuild/qqGuildv2SDKCommon.py', '_format_markdown_image_api_failure'),
    ('OlivOS/adapter/qqGuild/qqGuildv2SDKCommon.py', '_log_qq_upload'),
    ('OlivOS/nativeGUI/nativeWinUIAPI.py', 'menu_label'),
    ('OlivOS/nativeGUI/nativeWinUIAPI.py', 'getMenu'),
    ('OlivOS/nativeGUI/nativeWinUIAPI.py', 'get_window_title'),
    ('OlivOS/libBooter/libAstralQsignEXEModelAPI.py', 'sendLog'),
    ('OlivOS/libBooter/libAstralQsignEXEModelAPI.py', 'sendLogSim'),
}


def slots(value):
    return frozenset(PLACEHOLDER.findall(value))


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
    errors = catalog_errors()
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
    return 0


if __name__ == '__main__':
    sys.exit(main())
