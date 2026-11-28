# -*- coding: utf-8 -*-
"""QB特软 11 行新增清单（截图 2026-11-27）。

截图源：clipboard-2026-11-27T11-00-23-300Z-fdba8949.png
识读证据：tools/_crops_qb/（codes_all.png / col_*.png / code_stock_pair.png / bottom.png）

编号 0705 打头（与 QB特软分类编码一致），库内 0705xx=0 行 → 纯新增。
编号按行乱序：行3=070511，其余 01..10 与行号顺序一致（行4..11 = 03..10）。
品名统一 `QB 特软`（QB 与 特软 之间 1 空格——按图原样保留）。
"""

CATEGORY_ID = 86
CATEGORY_CODE = '0705'
CATEGORY_NAME = 'QB特软'
PARENT_ID = 8
LEVEL = 3

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '070501', 'QB 特软', '0.6黑色',  None,      '码', '1码', None, None),
    (2,  '070502', 'QB 特软', '0.8黑色',  None,      '码', '1码', None, None),
    (3,  '070511', 'QB 特软', '070# 1.2', '新猪皮纹', '码', '1码', None, None),
    (4,  '070503', 'QB 特软', '1.0黑色',  None,      '码', '1码', 2,    '2码'),
    (5,  '070504', 'QB 特软', '1.2黑色',  None,      '码', '1码', None, None),
    (6,  '070505', 'QB 特软', '1.4黑色',  None,      '码', '1码', None, None),
    (7,  '070506', 'QB 特软', '014# 0.6', None,      '码', '1码', None, None),
    (8,  '070507', 'QB 特软', '014# 0.8', None,      '码', '1码', None, None),
    (9,  '070508', 'QB 特软', '014# 1.0', None,      '码', '1码', None, None),
    (10, '070509', 'QB 特软', '014# 1.2', None,      '码', '1码', None, None),
    (11, '070510', 'QB 特软', '014# 1.4', None,      '码', '1码', None, None),
]

EXPECTED_CODES = ['0705%02d' % i for i in range(1, 12)]
BASELINE_TOTAL = 1914
BASELINE_CAT = 0
EXPECTED_TOTAL = 1925
EXPECTED_CAT = 11
