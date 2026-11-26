# -*- coding: utf-8 -*-
"""HT 分类 5 行商品清单（按截图行顺序，逐格识读定死）。"""
CATEGORY_ID = 94
CATEGORY_CODE = '0713'
CATEGORY_NAME = 'HT'
PARENT_ID = 8
LEVEL = 3

BASELINE_TOTAL = 1898
BASELINE_CAT = 0
BASELINE_CATEGORIES = 206
EXPECTED_TOTAL = 1903
EXPECTED_CAT = 5

# no, code, name, spec, model, base_unit, aux_unit, stock, aux_quantity
ROWS = [
    (1, '071301', 'HT加密特软针织', '0.6黑色', None, '码', '1码', None, None),
    (2, '071302', 'HT加密特软针织', '0.8黑色', None, '码', '1码', None, None),
    (3, '071303', 'HT加密特软针织', '1.0黑色', None, '码', '1码', None, None),
    (4, '071304', 'HT加密特软针织', '1.2黑色', None, '码', '1码', None, None),
    (5, '071305', 'HT加密特软针织', '1.4黑色', None, '码', '1码', None, None),
]

EXPECTED_SPEC_BY_ROW = {
    1: '0.6黑色', 2: '0.8黑色', 3: '1.0黑色', 4: '1.2黑色', 5: '1.4黑色',
}
