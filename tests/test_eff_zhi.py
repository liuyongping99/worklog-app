# -*- coding: utf-8 -*-
"""eff_zhi 口径的 L2 守门测试（2026-12-12）。

公共函数 blueprints._record_page_common.eff_zhi 是全仓摆放图「有效支数」唯一口径：
    manual_count 优先 → n_marks 回退(缺省 0) → is_unload 取负。

本文件守三件事：
  1. 公共函数本身的三要素与边界（改口径必须先改这里的期望）；
  2. 移动端 _placement_compare 真实调用公共函数、卸载图取负（mock 图片查询，无需 DB）；
  3. 三处注释锚点仍在（models 等价内联 + 两份前端 JS + 移动端两字段语义分离），
     防止「改口径只改代码、不同步锚点」造成的静默漂移。

L2 干净环境约束：不依赖生产库 / API key / paddle / cv2 / playwright。
"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from blueprints._record_page_common import eff_zhi
import blueprints.mobile_shipping as mobile_shipping


class EffZhiTests(unittest.TestCase):
    """公共函数三要素 + 边界。"""

    def test_manual_count_wins(self):
        # 人工输入优先于点击点数，哪怕点击点更多
        self.assertEqual(eff_zhi({'manual_count': 42, 'n_marks': 3, 'is_unload': 0}), 42)

    def test_manual_count_zero_does_not_fall_back(self):
        # 0 是合法输入（人工确认为 0 支），不能用 `or` 回退到 n_marks
        self.assertEqual(eff_zhi({'manual_count': 0, 'n_marks': 9, 'is_unload': 0}), 0)

    def test_falls_back_to_n_marks(self):
        self.assertEqual(eff_zhi({'manual_count': None, 'n_marks': 5, 'is_unload': 0}), 5)
        self.assertEqual(eff_zhi({'manual_count': None, 'n_marks': 0, 'is_unload': 0}), 0)

    def test_missing_n_marks_defaults_zero(self):
        self.assertEqual(eff_zhi({'manual_count': None, 'n_marks': None}), 0)
        self.assertEqual(eff_zhi({}), 0)

    def test_unload_negates_manual_count(self):
        self.assertEqual(eff_zhi({'manual_count': 42, 'n_marks': 3, 'is_unload': 1}), -42)

    def test_unload_negates_n_marks(self):
        self.assertEqual(eff_zhi({'manual_count': None, 'n_marks': 5, 'is_unload': 1}), -5)

    def test_unload_with_missing_count(self):
        self.assertEqual(eff_zhi({'manual_count': None, 'n_marks': None, 'is_unload': 1}), 0)

    def test_float_value_kept(self):
        self.assertEqual(eff_zhi({'manual_count': 3.5, 'n_marks': 1, 'is_unload': 0}), 3.5)
        self.assertEqual(eff_zhi({'manual_count': 3.5, 'n_marks': 1, 'is_unload': 1}), -3.5)


class MobilePlacementCompareTests(unittest.TestCase):
    """移动端订单页点数对比走公共口径（mock 掉图片查询，L2 干净环境可跑）。"""

    def test_unload_goes_negative(self):
        rec = {'id': 1, 'remark': '47支'}
        imgs = [
            {'manual_count': None, 'n_marks': 5, 'is_unload': 0, 'loose_count': 0},
            {'manual_count': 42, 'n_marks': 3, 'is_unload': 1, 'loose_count': 0},
        ]
        with mock.patch.object(mobile_shipping.PlacementImage, 'get_by_record', return_value=imgs):
            result = mobile_shipping._placement_compare(rec)
        # 5 点击点 + 42 卸载图取负 = -37；备注 47 → 判定不匹配
        self.assertEqual(result['zhi_actual'], -37)
        self.assertEqual(result['zhi_expected'], 47)
        self.assertFalse(result['zhi_match'])


class AnchorTests(unittest.TestCase):
    """注释锚点守门：改口径时这些必须同步。"""

    @staticmethod
    def _read(rel):
        with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
            return f.read()

    def test_models_inline_anchor_exists(self):
        # models → blueprints 分层倒置会循环依赖，只能保留等价内联；锚点不能丢
        src = self._read('models/order_placements.py')
        self.assertIn('_record_page_common.eff_zhi', src)
        self.assertIn('signed_count', src)

    def test_frontend_anchors_exist(self):
        for rel in ('static/js/placement_count.js', 'static/js/mobile_placement.js'):
            src = self._read(rel)
            self.assertIn('_record_page_common.py :: eff_zhi', src)
        # 函数名是页面与既有测试的引用契约，锚点升级不得改名
        self.assertIn('function effectiveZhi(', self._read('static/js/placement_count.js'))
        self.assertIn('function _effZhi(', self._read('static/js/mobile_placement.js'))

    def test_mobile_two_fields_semantics_separated(self):
        # effective_zhi 是图卡展示原值（不取负）；signed_count 才走公共函数参与汇总
        src = self._read('blueprints/mobile_shipping.py')
        self.assertIn('["signed_count"] = eff_zhi(', src)
        self.assertIn('["effective_zhi"] = _mc', src)


if __name__ == '__main__':
    unittest.main()
