# -*- coding: utf-8 -*-
"""TK 分类 5 行商品清单（按截图行顺序，逐格识读定死）。

行 = (行号, 商品编号, 商品全名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
本批：库存/辅助数量全空；型号全空；条码/售价 **** -> NULL。
"""
CATEGORY_ID = 96
CATEGORY_CODE = '0715'
CATEGORY_NAME = 'TK'
PARENT_ID = 8
LEVEL = 3

BASELINE_TOTAL = 1888
BASELINE_CAT = 0
BASELINE_CATEGORIES = 206
EXPECTED_TOTAL = 1893
EXPECTED_CAT = 5

# no, code, name, spec, model, base_unit, aux_unit, stock, aux_quantity
ROWS = [
    (1, '071501', 'TK猪皮纹', '0.6黑色', None, '码', '1码', None, None),
    (2, '071502', 'TK猪皮纹', '0.8黑色', None, '码', '1码', None, None),
    (3, '071503', 'TK猪皮纹', '1.0黑色', None, '码', '1码', None, None),
    (4, '071504', 'TK猪皮纹', '1.2黑色', None, '码', '1码', None, None),
    (5, '071505', 'TK猪皮纹', '1.4黑色', None, '码', '1码', None, None),
]

EXPECTED_SPEC_BY_ROW = {
    1: '0.6黑色', 2: '0.8黑色', 3: '1.0黑色', 4: '1.2黑色', 5: '1.4黑色',
}
