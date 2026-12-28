# -*- encoding: utf-8 -*-
r'''
_______________________    ________________
__  __ \__  /____  _/_ |  / /_  __ \_  ___/
_  / / /_  /  __  / __ | / /_  / / /____ \
/ /_/ /_  /____/ /  __ |/ / / /_/ /____/ /
\____/ /_____/___/  _____/  \____/ /____/

@File      :   OlivOS/core/core/accountMetadataL10N.py
@Author    :   lunzhiPenxil仑质
@Contact   :   lunzhipenxil@gmail.com
@License   :   AGPL
@Copyright :   (C) 2020-2026, OlivOS-Team
@Desc      :   账号编辑元数据的显示标签兼容层；真源统一在 L10NDataAPI
'''

import OlivOS
from OlivOS.core.L10N import L10NDataAPI

_METADATA_KEYS = (
    'accountMetadata_0001', 'accountMetadata_0002', 'accountMetadata_0003', 'accountMetadata_0004',
    'accountMetadata_0005', 'accountMetadata_0006', 'accountMetadata_0007', 'accountMetadata_0008',
    'accountMetadata_0009', 'accountMetadata_0010', 'accountMetadata_0011', 'accountMetadata_0012',
    'accountMetadata_0013', 'accountMetadata_0014', 'accountMetadata_0015', 'accountMetadata_0016',
    'accountMetadata_0017', 'accountMetadata_0018', 'accountMetadata_0019', 'accountMetadata_0020',
    'accountMetadata_0021', 'accountMetadata_0022', 'accountMetadata_0023', 'accountMetadata_0024',
    'accountMetadata_0025', 'accountMetadata_0026', 'accountMetadata_0027', 'accountMetadata_0028',
    'accountMetadata_0029', 'accountMetadata_0030', 'accountMetadata_0031', 'accountMetadata_0032',
    'accountMetadata_0033', 'accountMetadata_0034', 'accountMetadata_0035', 'accountMetadata_0036',
    'accountMetadata_0037', 'accountMetadata_0038', 'accountMetadata_0039', 'accountMetadata_0040',
    'accountMetadata_0041', 'accountMetadata_0042', 'accountMetadata_0043', 'accountMetadata_0044',
    'accountMetadata_0045', 'accountMetadata_0046', 'accountMetadata_0047', 'accountMetadata_0048',
    'accountMetadata_0049', 'accountMetadata_0050', 'accountMetadata_0051', 'accountMetadata_0052',
    'accountMetadata_0053', 'accountMetadata_0054', 'accountMetadata_0055', 'accountMetadata_0056',
    'accountMetadata_0057', 'accountMetadata_0058', 'accountMetadata_0059', 'accountMetadata_0060',
    'accountMetadata_0061', 'accountMetadata_0062', 'accountMetadata_0063', 'multiLoginUIAPI_0060',
    'accountMetadata_0064', 'accountMetadata_0065', 'accountMetadata_0066', 'accountMetadata_0067',
    'accountMetadata_0068', 'accountMetadata_0069', 'accountMetadata_0070', 'accountMetadata_0071',
    'accountMetadata_0072', 'accountMetadata_0073', 'accountMetadata_0074', 'accountMetadata_0075',
    'accountMetadata_0076', 'accountMetadata_0077', 'accountMetadata_0078', 'accountMetadata_0079',
    'accountMetadata_0080', 'accountMetadata_0081', 'accountMetadata_0082', 'accountMetadata_0083',
    'nativeWinUIAPI_0037', 'nativeWinUIAPI_0018', 'accountMetadata_0084', 'accountMetadata_0085',
    'accountMetadata_0086', 'accountMetadata_0087', 'accountMetadata_0088', 'accountMetadata_0089',
    'accountMetadata_0090', 'accountMetadata_0091', 'accountMetadata_0092', 'accountMetadata_0093',
    'accountMetadata_0094', 'accountMetadata_0095', 'accountMetadata_0096', 'accountMetadata_0097',
    'accountMetadata_0098', 'accountMetadata_0099', 'accountMetadata_0100', 'accountMetadata_0101',
    'accountMetadata_0102', 'accountMetadata_0103', 'accountMetadata_0104',
)

_ZH_TO_KEY = {
    L10NDataAPI.dictL10NSTR['zh-CN'][key]: key
    for key in _METADATA_KEYS
}

ACCOUNT_METADATA_EN = {
    L10NDataAPI.dictL10NSTR['zh-CN'][key]: L10NDataAPI.dictL10NSTR['en-US'][key]
    for key in _METADATA_KEYS
}


def get_label(source, language=None):
    target = language or OlivOS.L10NAPI.get_language()
    key = _ZH_TO_KEY.get(source)
    if key is None:
        return source
    if target in L10NDataAPI.dictL10NSTR and key in L10NDataAPI.dictL10NSTR[target]:
        return L10NDataAPI.dictL10NSTR[target][key]
    return L10NDataAPI.dictL10NSTR[L10NDataAPI.flagL10NSelectionDefault].get(key, source)


def value_label_map(source_map, language=None):
    return {key: get_label(value, language) for key, value in source_map.items()}


def label_translation_map(source_map, language=None):
    return {key: get_label(key, language) for key in source_map}
