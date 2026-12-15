# -*- coding: utf-8 -*-
"""磅布三文治两族判定 + 路由分离单测（2026-12-14 用户口径）。

用户口径：
  「区分好环保磅布三文治和普通的黑磅布三文治，白磅布三文治。
    普通的，不带环保字样、7P/15P/18P/21P 字样。」

两族是两种物理标签，退化路径必须分家：
  eco   环保族 → KIND_REDSTAMP（整图 + 红章确认）。2×2 横版表格，厚度藏在
        「规格」值里，没有独立厚度行；分行会把 2 行表格切碎，实测 0/3 读不出厚度。
        环保族都有塑料膜包装、拍照必带反光 → 无红章时降级 glare（反光抑制整图）。
  plain 普通族（黑/白/B级）→ KIND_FORM_NOLINES（4 行无表格线表单，厚度独立行）。

覆盖点：
  1. 环保 + 7P/15P/18P/21P 前缀都归 eco（这些前缀只印在标签上，不进商品档案，
     原先进不了任何变体集合）；简写「环保三文治」「7P环保三文治」也归 eco
  2. 黑/白/B级（含带空格写法 'B级 磅布三文治'）归 plain
  3. 非本族商品不误判（杂胶/路华里/鱼鳞布等）
  4. 数字紧邻时不误命中（'117P' 不是 7P/17P 家族前缀）
  5. 路由：eco → redstamp；eco 排除 redstamp（图像确认无红章）→ glare（整图），
     **不得**落回 form_nolines
  6. plain → form_nolines
"""
import unittest

from blueprints.ocr.preprocess import (
    PANGU_FAMILY_ECO, PANGU_FAMILY_PLAIN, pangbu_family,
)
from blueprints.ocr_engine import (
    KIND_FORM_NOLINES, KIND_GLARE, KIND_REDSTAMP, ocr_preprocess_kind,
)


class PangbuFamilyClassifyTests(unittest.TestCase):
    """族判定纯函数 — 8 项。"""

    def test_eco_plain_name(self):
        self.assertEqual(pangbu_family('环保磅布三文治'), PANGU_FAMILY_ECO)

    def test_eco_with_7p(self):
        self.assertEqual(pangbu_family('7P环保磅布三文治'), PANGU_FAMILY_ECO)

    def test_eco_with_15p(self):
        self.assertEqual(pangbu_family('15P环保磅布三文治'), PANGU_FAMILY_ECO)

    def test_eco_with_18p_without_eco_word(self):
        """18P 前缀本身即环保族证据（标签只印 18P磅布三文治 的情形）。"""
        self.assertEqual(pangbu_family('18P磅布三文治'), PANGU_FAMILY_ECO)

    def test_eco_with_21p(self):
        self.assertEqual(pangbu_family('21P 环保磅布三文治'), PANGU_FAMILY_ECO)

    def test_eco_short_names_without_pangbu_word(self):
        """简写「环保三文治」「7P环保三文治」(省「磅布」二字)同样属环保族。"""
        for name in ('环保三文治', '7P环保三文治'):
            with self.subTest(name=name):
                self.assertEqual(pangbu_family(name), PANGU_FAMILY_ECO)

    def test_plain_black_white(self):
        for name in ('黑磅布三文治', '白磅布三文治'):
            with self.subTest(name=name):
                self.assertEqual(pangbu_family(name), PANGU_FAMILY_PLAIN)

    def test_plain_b_level_both_spellings(self):
        """'B级 磅布三文治'(带空格) 与 'B级磅布三文治' 都必须判 plain。"""
        for name in ('B级磅布三文治', 'B级 磅布三文治'):
            with self.subTest(name=name):
                self.assertEqual(pangbu_family(name), PANGU_FAMILY_PLAIN)

    def test_other_products_return_none(self):
        for name in ('磅布杂胶', '环保杂胶', '7P环保路华里', '环保HA鱼鳞布',
                     '无纺布', '纯胶', ''):
            with self.subTest(name=name):
                self.assertIsNone(pangbu_family(name))

    def test_near_miss_p_prefix_not_matched(self):
        """'117P' 里的 17P 不该被当家族前缀 → 泛称不判定。"""
        self.assertIsNone(pangbu_family('117P磅布三文治'))

    def test_non_string_and_none_safe(self):
        self.assertIsNone(pangbu_family(None))
        self.assertIsNone(pangbu_family(12345))


class PangbuFamilyRoutingTests(unittest.TestCase):
    """路由分离 — 5 项。"""

    def test_eco_routes_to_redstamp(self):
        self.assertEqual(ocr_preprocess_kind('环保磅布三文治'), KIND_REDSTAMP)

    def test_eco_prefix_variants_route_to_redstamp(self):
        """15P/18P/21P 写法与 7P 同路（原先只有子串「环保」能命中）。"""
        for name in ('15P环保磅布三文治', '18P磅布三文治',
                     '21P环保磅布三文治', '7P环保磅布三文治'):
            with self.subTest(name=name):
                self.assertEqual(ocr_preprocess_kind(name), KIND_REDSTAMP)

    def test_eco_without_red_stamp_degrades_to_glare_not_form(self):
        """图像确认无红章 → glare(反光抑制整图,环保族塑料膜必带反光)。
        绝不落回 form_nolines(会切碎表格丢规格行)。"""
        for name in ('环保磅布三文治', '环保三文治'):
            with self.subTest(name=name):
                kind = ocr_preprocess_kind(name,
                                           exclude_kinds=(KIND_REDSTAMP,))
                self.assertEqual(kind, KIND_GLARE)
                self.assertNotEqual(kind, KIND_FORM_NOLINES)

    def test_plain_routes_to_form_nolines(self):
        for name in ('黑磅布三文治', '白磅布三文治',
                     'B级磅布三文治', 'B级 磅布三文治'):
            with self.subTest(name=name):
                self.assertEqual(ocr_preprocess_kind(name), KIND_FORM_NOLINES)

    def test_eco_never_form_nolines(self):
        """回归闸门：环保族任何写法都不得落到分行 OCR。"""
        for name in ('环保磅布三文治', '7P环保磅布三文治',
                     '15P环保磅布三文治', '18P磅布三文治',
                     '环保三文治', '7P环保三文治'):
            with self.subTest(name=name):
                self.assertNotEqual(ocr_preprocess_kind(name), KIND_FORM_NOLINES)


if __name__ == '__main__':
    unittest.main()
