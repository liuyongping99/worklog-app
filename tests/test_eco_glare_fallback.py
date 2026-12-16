# -*- coding: utf-8 -*-
"""环保族「塑料膜反光」兜底单测（2026-12-15）。

规则（用户拍板）: 环保族都有塑料膜包装，拍照必带反光。
  - 红章白名单确认无章 → 降级 glare（反光抑制整图），不落回 form_nolines；
  - 红章占比误报「有章」（0.3% 阈值偶发越线，事件 3350 ratio=0.0032）走
    redstamp 四遍仍读不出「数字.数字」时，补跑一遍 glare 取优（只在缺厚度
    时触发，正常带章样本零额外开销）。

防回归重点:
  1. 环保族缺厚度小数 → 补跑 glare 且厚度版本胜出
  2. 环保族已有厚度小数 → 不补跑（零额外开销）
  3. 非环保族 → 不补跑
  4. 简写「环保三文治」同样触发
  5. glare pass 异常 → 沿用原结果不抛
  6. 两出口 extract_text / extract_text_with_conf 同构
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import (
    PaddleOCREngine, KIND_REDSTAMP,
)


def _fake(line):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, 0.95]]]]


def _fake_lines(lines):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, 0.95]] for line in lines]]


class EcoGlareFallbackHelperTests(unittest.TestCase):

    def _eng(self, side_effect):
        eng = PaddleOCREngine()
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(side_effect=side_effect)
        return eng

    def test_eco_missing_thickness_runs_glare_and_picks_thickness(self):
        eng = self._eng([_fake('规格：1.4黑色')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        lines, _confs = eng._eco_glare_fallback(
            ['品名：', '规格：4黑色'], [0.9, 0.9], img, eng._ocr, '环保磅布三文治')
        self.assertTrue(any('1.4' in l for l in lines), lines)
        self.assertEqual(eng._ocr.ocr.call_count, 1)

    def test_eco_short_name_triggers(self):
        eng = self._eng([_fake('规格：1.4黑色')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        lines, _ = eng._eco_glare_fallback(
            ['规格：4黑色'], [0.9], img, eng._ocr, '环保三文治')
        self.assertTrue(any('1.4' in l for l in lines), lines)
        self.assertEqual(eng._ocr.ocr.call_count, 1)

    def test_eco_with_thickness_no_extra_pass(self):
        eng = self._eng([_fake('规格：9.9黑色')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        lines, _ = eng._eco_glare_fallback(
            ['规格：1.4黑色'], [0.9], img, eng._ocr, '环保磅布三文治')
        self.assertEqual(lines, ['规格：1.4黑色'])
        self.assertEqual(eng._ocr.ocr.call_count, 0)

    def test_non_eco_no_extra_pass(self):
        for name in ('纯胶', '黑磅布三文治', None, ''):
            with self.subTest(name=name):
                eng = self._eng([_fake('规格：9.9黑色')])
                img = np.zeros((100, 100, 3), dtype=np.uint8)
                lines, _ = eng._eco_glare_fallback(
                    ['规格：4黑色'], [0.9], img, eng._ocr, name)
                self.assertEqual(lines, ['规格：4黑色'])
                self.assertEqual(eng._ocr.ocr.call_count, 0)

    def test_glare_exception_keeps_original(self):
        eng = self._eng([RuntimeError('boom')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda img, k: img):
            lines, _ = eng._eco_glare_fallback(
                ['规格：4黑色'], [0.9], img, eng._ocr, '环保三文治')
        self.assertEqual(lines, ['规格：4黑色'])


class EcoGlareFallbackOutletTests(unittest.TestCase):
    """两出口同构：redstamp R 单遍无厚度 → glare 补厚度。"""

    @staticmethod
    def _engine(side_effect):
        eng = PaddleOCREngine()
        eng._ensure_model = mock.MagicMock()
        eng._resize_if_needed = mock.MagicMock(
            return_value=np.zeros((100, 100, 3), dtype=np.uint8))
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(side_effect=side_effect)
        return eng

    def _run(self, outlet):
        # glare pass 输出与线上 3350 实测同构的四行（品名/型号/规格/1.4黑色）
        glare = _fake_lines(['品名：', '18P三文治中硬', '规格：', '1.4黑色'])
        # R 单遍无厚度 + glare 兜底(隔离锐化兜底,聚焦 eco glare 行为)
        passes = [_fake('规格：4黑色'), glare]
        eng = self._engine(passes)
        with mock.patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                        return_value=(0.004, True)), \
                mock.patch.object(PaddleOCREngine, '_redstamp_sharp_fallback',
                                  side_effect=lambda lines, confs, img, ocr: (lines, confs)), \
                mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                           side_effect=lambda img, k: img), \
                mock.patch('blueprints.ocr_engine._sharpen_for_ocr',
                           side_effect=lambda img: img), \
                mock.patch('blueprints.ocr_engine._to_grayscale',
                           side_effect=lambda img: img):
            if outlet == 'text':
                text = eng.extract_text(b'x', preprocess_kind=KIND_REDSTAMP,
                                        product_name='环保三文治')
            else:
                text, _conf = eng.extract_text_with_conf(
                    b'x', preprocess_kind=KIND_REDSTAMP,
                    product_name='环保三文治')
        self.assertIn('1.4', text)
        self.assertEqual(eng._ocr.ocr.call_count, 2)

    def test_extract_text_uses_glare_fallback(self):
        self._run('text')

    def test_extract_text_with_conf_uses_glare_fallback(self):
        self._run('conf')


if __name__ == '__main__':
    unittest.main()
