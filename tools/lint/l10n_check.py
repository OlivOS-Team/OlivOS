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
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            name = function.attr if isinstance(function, ast.Attribute) else (
                function.id if isinstance(function, ast.Name) else '')
            if name not in ('getTrans', 'getTransByL10N', 't'):
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                warnings.append('%s:%s 动态翻译源无法校验' % (
                    path.relative_to(ROOT), node.lineno))
                continue
            if node.args[0].value not in values:
                errors.append('%s:%s 未在目录中: %s' % (
                    path.relative_to(ROOT), node.lineno, node.args[0].value))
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
