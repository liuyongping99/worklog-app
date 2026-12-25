# -*- coding: utf-8 -*-
"""磅布三文治无表格线族（黑/白）+ 环保表格线族判定与路由分离单测。

用户口径（2026-12-14 定两族，2026-12-25 收窄 pangbu_family）：
  「pangbu_family 应该只包含黑磅布三文治和白磅布三文治两个大类，
    环保磅布三文治都是有表格线的。」

两个判定正交，对应两种物理标签，退化路径必须分家：
  pangbu_family          仅黑/白 → KIND_FORM_NOLINES（4 行无表格线表单，厚度独立行）
  eco_pangbu_table_family 环保 + 7P/15P/18P/21P → KIND_REDSTAMP（整图 + 红章确认）。
        2×2 横版表格，厚度藏在「规格」值里，没有独立厚度行；分行会把 2 行切碎，
        实测 0/3 读不出厚度；无红章时降级 glare（反光抑制整图）。
  B级磅布三文治已从 pangbu_family 移出，仍由 _FORM_NOLINES_VARIANTS / 品类码兜底。

覆盖点：
  1. pangbu_family 只对黑/白返回 plain；环保/前缀/B级/泛称一律 None
  2. eco_pangbu_table_family 对环保 + 7P/15P/18P/21P 及简写返回 eco
  3. 非本族商品不误判（杂胶/路华里/鱼鳞布等），数字紧邻不误命中（117P）
  4. 路由：环保 → redstamp；排除 redstamp → glare（整图），绝不落 form_nolines
  5. 路由：黑/白/B级 → form_nolines
"""
import unittest

from blueprints.ocr.preprocess import (
    PANGU_FAMILY_ECO, PANGU_FAMILY_PLAIN, pangbu_family,
    eco_pangbu_table_family,
)
from blueprints.ocr_engine import (
    KIND_FORM_NOLINES, KIND_GLARE, KIND_REDSTAMP, ocr_preprocess_kind,
)


class PangbuFamilyClassifyTests(unittest.TestCase):
    """两个正交判定纯函数。"""

    def test_pangbu_family_only_black_and_white(self):
        """2026-12-25 口径：pangbu_family 只含黑/白两个大类。"""
        for name in ('黑磅布三文治', '白磅布三文治'):
            with self.subTest(name=name):
                self.assertEqual(pangbu_family(name), PANGU_FAMILY_PLAIN)

    def test_pangbu_family_excludes_eco_and_b_level(self):
        """环保(含 7P/15P/18P/21P)与 B级都不进 pangbu_family。"""
        for name in ('环保磅布三文治', '7P环保磅布三文治', '15P环保磅布三文治',
                     '18P磅布三文治', '21P 环保磅布三文治', '环保三文治',
                     'B级磅布三文治', 'B级 磅布三文治', '磅布三文治'):
            with self.subTest(name=name):
                self.assertIsNone(pangbu_family(name))

    def test_eco_pangbu_table_family(self):
        """环保表格线族：含「环保」或 7P/15P/18P/21P 前缀，含简写。"""
        for name in ('环保磅布三文治', '7P环保磅布三文治', '15P环保磅布三文治',
                     '18P磅布三文治', '21P 环保磅布三文治',
                     '环保三文治', '7P环保三文治'):
            with self.subTest(name=name):
                self.assertEqual(eco_pangbu_table_family(name), PANGU_FAMILY_ECO)

    def test_eco_pangbu_table_family_excludes_plain_and_others(self):
        for name in ('黑磅布三文治', '白磅布三文治', 'B级磅布三文治',
                     '磅布杂胶', '环保杂胶', '7P环保路华里', '环保HA鱼鳞布',
                     '无纺布', '纯胶', '117P磅布三文治', ''):
            with self.subTest(name=name):
                self.assertIsNone(eco_pangbu_table_family(name))

    def test_other_products_return_none(self):
        for name in ('磅布杂胶', '环保杂胶', '7P环保路华里', '环保HA鱼鳞布',
                     '无纺布', '纯胶', ''):
            with self.subTest(name=name):
                self.assertIsNone(pangbu_family(name))

    def test_near_miss_p_prefix_not_matched(self):
        """'117P' 里的 17P 不该被当家族前缀 → 泛称不判定。"""
        self.assertIsNone(eco_pangbu_table_family('117P磅布三文治'))

    def test_non_string_and_none_safe(self):
        for fn in (pangbu_family, eco_pangbu_table_family):
            with self.subTest(fn=fn.__name__):
                self.assertIsNone(fn(None))
                self.assertIsNone(fn(12345))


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
                self.assertIsNone(pangbu_family(name))
                self.assertNotEqual(ocr_preprocess_kind(name), KIND_FORM_NOLINES)
                self.assertEqual(ocr_preprocess_kind(name), KIND_REDSTAMP)


if __name__ == '__main__':
    unittest.main()
