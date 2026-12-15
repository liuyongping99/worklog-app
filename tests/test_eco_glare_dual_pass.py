# -*- coding: utf-8 -*-
"""环保族「原图 + glare 双遍取优」单测（2026-12-15 B 方案）。

规则（用户拍板 B）：环保族无红章 → kind=glare 时，同一张图跑两遍同一个
PaddleOCR——第一遍原图，第二遍 glare 抑制——用 _pick_best_of_n 取优
（厚度 pattern 权重最高）。不按反光强度分两套算法（避免新误判源）。

覆盖点：
  1. 环保族 glare：原图无厚度 + glare 有厚度 → 厚度版胜，跑 2 遍
  2. 环保族 glare：原图有厚度 + glare 无厚度 → 原图胜（同分/厚度优先守恒）
  3. 非环保族（无纺布等）glare → 仍单遍，零行为变化
  4. 简写「环保三文治」同样触发双遍
  5. glare pass 异常 → 回退原图结果，不抛
  6. 两出口 extract_text / extract_text_with_conf 同构
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import (
    PaddleOCREngine, KIND_GLARE, KIND_REDSTAMP,
)


def _fake(line, conf=0.95):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, conf]]]]


def _fake_lines(lines):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, 0.95]] for line in lines]]


class EcoGlareDualPassHelperTests(unittest.TestCase):

    def _eng(self, side_effect):
        eng = PaddleOCREngine()
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(side_effect=side_effect)
        return eng

    def test_eco_dual_pass_picks_thickness_and_runs_twice(self):
        """原图漏厚度、glare 读到 1.4 → 厚度版胜，恰好 2 次 OCR。"""
        eng = self._eng([_fake('规格：4黑色'), _fake('规格：1.4黑色')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda im, k: im):
            lines, _ = eng._eco_glare_dual_pass(
                img, eng._ocr, '环保磅布三文治')
        self.assertTrue(any('1.4' in l for l in lines), lines)
        self.assertEqual(eng._ocr.ocr.call_count, 2)

    def test_eco_dual_pass_original_thickness_wins(self):
        """原图已读到厚度、glare 无厚度 → 原图胜（厚度优先守恒）。"""
        eng = self._eng([_fake('规格：0.8黑色'), _fake('规格：8黑色')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda im, k: im):
            lines, _ = eng._eco_glare_dual_pass(
                img, eng._ocr, '环保磅布三文治')
        self.assertTrue(any('0.8' in l for l in lines), lines)
        self.assertEqual(eng._ocr.ocr.call_count, 2)

    def test_non_eco_returns_none_no_ocr(self):
        """非环保族（无纺布/纯胶/黑三文治/None）→ 返回 None，不额外跑。"""
        for name in ('无纺布', '纯胶', '黑磅布三文治', None, ''):
            with self.subTest(name=name):
                eng = self._eng([_fake('规格：1.4黑色')])
                img = np.zeros((100, 100, 3), dtype=np.uint8)
                r = eng._eco_glare_dual_pass(img, eng._ocr, name)
                self.assertIsNone(r)
                self.assertEqual(eng._ocr.ocr.call_count, 0)

    def test_short_name_triggers(self):
        eng = self._eng([_fake('规格：4黑色'), _fake('规格：1.4黑色')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda im, k: im):
            lines, _ = eng._eco_glare_dual_pass(img, eng._ocr, '环保三文治')
        self.assertTrue(any('1.4' in l for l in lines), lines)
        self.assertEqual(eng._ocr.ocr.call_count, 2)

    def test_glare_pass_exception_falls_back_to_original(self):
        """glare pass 抛异常 → 回退原图结果，不抛。"""
        eng = self._eng([_fake('规格：4黑色'), RuntimeError('boom')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda im, k: im):
            lines, _ = eng._eco_glare_dual_pass(
                img, eng._ocr, '环保三文治')
        self.assertTrue(any('4黑色' in l for l in lines), lines)


class EcoGlareDualPassOutletTests(unittest.TestCase):
    """两出口同构：lux glare kind 下环保族双遍取优。"""

    @staticmethod
    def _engine(side_effect):
        eng = PaddleOCREngine()
        eng._ensure_model = mock.MagicMock()
        eng._resize_if_needed = mock.MagicMock(
            return_value=np.zeros((100, 100, 3), dtype=np.uint8))
        eng._deskew_resized = mock.MagicMock(
            side_effect=lambda r, k=None: (r, 0.0))
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(side_effect=side_effect)
        return eng

    def _run(self, outlet):
        # 原图漏厚度、glare 读到 1.4 → 双遍取优应输出 1.4
        passes = [_fake('规格：4黑色'),
                  _fake_lines(['品名：', '18P三文治中硬', '规格：', '1.4黑色'])]
        eng = self._engine(passes)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda img, k: img):
            if outlet == 'text':
                text = eng.extract_text(b'x', preprocess_kind=KIND_GLARE,
                                        product_name='环保三文治')
            else:
                text, _conf = eng.extract_text_with_conf(
                    b'x', preprocess_kind=KIND_GLARE,
                    product_name='环保三文治')
        self.assertIn('1.4', text)
        self.assertEqual(eng._ocr.ocr.call_count, 2)

    def test_extract_text_dual_pass(self):
        self._run('text')

    def test_extract_text_with_conf_dual_pass(self):
        self._run('conf')

    def test_non_eco_outlet_single_pass(self):
        """非环保族 glare kind → 单遍，零行为变化。"""
        eng = self._engine([_fake('规格：1.4黑色')])
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda img, k: img):
            text = eng.extract_text(b'x', preprocess_kind=KIND_GLARE,
                                    product_name='无纺布')
        self.assertIn('1.4', text)
        self.assertEqual(eng._ocr.ocr.call_count, 1)


if __name__ == '__main__':
    unittest.main()
