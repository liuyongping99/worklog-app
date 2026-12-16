# -*- coding: utf-8 -*-
r"""红章白名单「图像确认 + 无红章降级」单测（2026-12-14）。

规则（用户拍板）:
  白名单命中 redstamp 后不再必走红章,而是做图像确认:
    - 检测到红章 → 仍走 redstamp;
    - 无红章     → 按品名排除 redstamp 轨重算 → form_nolines / glare / None,
                   即「无红章走其他路径(褶皱/反光/普通)」。

防回归重点:
  1. detect_red_stamp_ratio 对真红/无红的判定与阈值边界
  2. ocr_preprocess_kind(exclude_kinds=('redstamp',)) 降级正确
  3. _confirm_redstamp_kind 只在 kind=='redstamp' 时介入;异常保持 redstamp
  4. 端到端:无红章降级后走单遍 default(不是 redstamp 的多遍取优)
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import (
    PaddleOCREngine, ocr_preprocess_kind,
    KIND_FORM_NOLINES, KIND_GLARE, KIND_REDSTAMP,
)
from blueprints.ocr.preprocess import detect_red_stamp_ratio, RED_STAMP_MIN_RATIO


def _img(red_pixels=0, total=10000):
    """构造白底 + 指定数量纯红像素的 RGB 图。"""
    arr = np.full((total, 3), 255, dtype=np.uint8)          # 白底
    arr[:red_pixels] = (255, 0, 0)                          # 纯红
    return arr.reshape(100, 100, 3)


class DetectRedStampRatioTests(unittest.TestCase):

    def test_all_white_no_stamp(self):
        ratio, has = detect_red_stamp_ratio(_img(0))
        self.assertEqual(ratio, 0.0)
        self.assertFalse(has)

    def test_all_red_has_stamp(self):
        ratio, has = detect_red_stamp_ratio(_img(10000))
        self.assertGreater(ratio, 0.9)
        self.assertTrue(has)

    def test_above_threshold_detected(self):
        # 1% 红 > 阈值 0.3% → 有红章
        _r, has = detect_red_stamp_ratio(_img(int(10000 * 0.01)))
        self.assertTrue(has)

    def test_below_threshold_not_detected(self):
        # 0.1% 红 < 阈值 0.3% → 无红章(降级)
        _r, has = detect_red_stamp_ratio(_img(int(10000 * 0.001)))
        self.assertFalse(has)

    def test_threshold_value_is_conservative(self):
        """阈值必须 <= 真红章实测下界(0.008),否则会漏降真红章。"""
        self.assertLessEqual(RED_STAMP_MIN_RATIO, 0.008)

    def test_faded_only_pink_not_stamp_even_above_ratio(self):
        """2026-12-15 深红核心判别:粉红占比越线(≥0.3%)但无深红核心 → 无章。

        事件 3350(环保三文治,塑膜反光偏红, ratio 0.315%) 的合成等价物。
        """
        arr = np.full((100, 100, 3), 255, dtype=np.uint8)
        arr[:200] = (235, 200, 195)    # 粉红: H≈7,S≈43 → faded 命中、core 不命中
        ratio, has = detect_red_stamp_ratio(arr)
        self.assertGreaterEqual(ratio, 0.003)
        self.assertFalse(has, '只有浅红没有深红核心,不应判有章')

    def test_core_red_below_ratio_threshold_not_stamp(self):
        """深红核心存在但总占比 < 0.3% → 仍无章(双条件都要满足)。"""
        arr = np.full((100, 100, 3), 255, dtype=np.uint8)
        arr[0, :10] = (255, 0, 0)      # 0.1% 纯深红(10 px)
        ratio, has = detect_red_stamp_ratio(arr)
        self.assertLess(ratio, 0.003)
        self.assertFalse(has)

    def test_real_fixture_3350_no_stamp_and_1317_has_stamp(self):
        """真实样本:3350(无章误报) → False;1317(明显红章) → True。"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        from PIL import Image
        p3350 = os.path.join(root, 'tests', 'fixtures', 'ocr_golden_set',
                             '3350_6552.jpg')
        p1317 = os.path.join(root, 'tests', 'fixtures', 'ocr_golden_set',
                             '1317_3570.jpg')
        arr = np.array(Image.open(p3350).convert('RGB'))
        ratio, has = detect_red_stamp_ratio(arr)
        self.assertGreaterEqual(ratio, 0.003)
        self.assertFalse(has, '3350 是塑膜偏色,无深红核心,不应判有章')
        arr = np.array(Image.open(p1317).convert('RGB'))
        _ratio, has = detect_red_stamp_ratio(arr)
        self.assertTrue(has, '1317 有清晰红章,必须判有章')

    def test_exception_returns_has_stamp_true(self):
        """异常(如图像非数组)时保守按有红章处理,绝不误降级。"""
        _r, has = detect_red_stamp_ratio(None)   # None 会在取 shape 时抛异常
        self.assertTrue(has)


class PreprocessKindExcludeTests(unittest.TestCase):

    def test_whitelist_hits_redstamp(self):
        self.assertEqual(ocr_preprocess_kind('纯胶'), KIND_REDSTAMP)
        self.assertEqual(ocr_preprocess_kind('环保杂胶'), KIND_REDSTAMP)

    def test_exclude_redstamp_downgrades_to_none(self):
        """排除 redstamp 轨后,纯胶/杂胶不属于其他白名单 → None(普通路径)。"""
        for name in ('纯胶', '环保杂胶', 'HA猪皮纹特软'):
            with self.subTest(name=name):
                self.assertIsNone(
                    ocr_preprocess_kind(name, exclude_kinds=(KIND_REDSTAMP,)))

    def test_exclude_does_not_affect_other_kinds(self):
        """排除 redstamp 不影响 form_nolines / glare 路由。"""
        self.assertEqual(
            ocr_preprocess_kind('黑磅布三文治', exclude_kinds=(KIND_REDSTAMP,)),
            KIND_FORM_NOLINES)
        self.assertEqual(
            ocr_preprocess_kind('无纺布', exclude_kinds=(KIND_REDSTAMP,)),
            KIND_GLARE)

    def test_default_none_param_preserves_behavior(self):
        """不传 exclude_kinds 时与原行为完全一致。"""
        self.assertEqual(ocr_preprocess_kind('纯胶'), KIND_REDSTAMP)


class ConfirmRedstampKindTests(unittest.TestCase):

    def _eng(self):
        eng = PaddleOCREngine()
        return eng

    def test_non_redstamp_kind_untouched(self):
        eng = self._eng()
        for k in (None, KIND_FORM_NOLINES, KIND_GLARE):
            with self.subTest(kind=k):
                self.assertEqual(
                    eng._confirm_redstamp_kind(k, np.zeros((10, 10, 3)), '纯胶'), k)

    def test_redstamp_with_stamp_stays(self):
        eng = self._eng()
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        return_value=(0.05, True)):
            self.assertEqual(
                eng._confirm_redstamp_kind(KIND_REDSTAMP, np.zeros((10, 10, 3)), '纯胶'),
                KIND_REDSTAMP)

    def test_redstamp_without_stamp_downgrades(self):
        eng = self._eng()
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        return_value=(0.0005, False)):
            self.assertIsNone(
                eng._confirm_redstamp_kind(KIND_REDSTAMP, np.zeros((10, 10, 3)), '纯胶'))

    def test_detect_exception_keeps_redstamp(self):
        """检测异常时保持 redstamp(不改变既有行为)。"""
        eng = self._eng()
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        side_effect=RuntimeError('boom')):
            self.assertEqual(
                eng._confirm_redstamp_kind(KIND_REDSTAMP, np.zeros((10, 10, 3)), '纯胶'),
                KIND_REDSTAMP)


class EndToEndRoutingTests(unittest.TestCase):

    @staticmethod
    def _engine(line):
        eng = PaddleOCREngine()
        bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
        fake = [[[bbox, [line, 0.95]]]]
        eng._ensure_model = mock.MagicMock()
        eng._resize_if_needed = mock.MagicMock(
            return_value=np.zeros((100, 100, 3), dtype=np.uint8))
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(return_value=fake)
        return eng

    def test_no_stamp_runs_single_pass_default(self):
        """无红章 → 降级 default,只跑 1 遍 _ocr(不是 redstamp 的多遍取优)。"""
        eng = self._engine('品名：纯胶\n规格：1.2黑软纯胶')
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        return_value=(0.0002, False)):
            text = eng.extract_text(b'x', preprocess_kind=KIND_REDSTAMP,
                                    product_name='纯胶')
        self.assertIn('1.2', text)
        self.assertEqual(eng._ocr.ocr.call_count, 1,
                         '无红章降级后应只跑 1 遍 default')

    def test_with_stamp_runs_single_pass(self):
        """有红章 → redstamp 单遍 R 通道(2026-12-15 收敛,不再多遍取优)。"""
        eng = self._engine('品名：纯胶\n规格：1.2黑软纯胶')
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        return_value=(0.08, True)):
            eng.extract_text(b'x', preprocess_kind=KIND_REDSTAMP,
                             product_name='纯胶')
        self.assertEqual(eng._ocr.ocr.call_count, 1,
                           '有红章应走 redstamp 单遍 R 通道')

    def test_with_conf_also_downgrades(self):
        """extract_text_with_conf 与 extract_text 同构:无红章同样降级。"""
        eng = self._engine('品名：纯胶\n规格：1.2黑软纯胶')
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        return_value=(0.0002, False)):
            text, conf = eng.extract_text_with_conf(
                b'x', preprocess_kind=KIND_REDSTAMP, product_name='纯胶')
        self.assertIn('1.2', text)
        self.assertGreater(conf, 0)
        self.assertEqual(eng._ocr.ocr.call_count, 1)


if __name__ == '__main__':
    unittest.main()
