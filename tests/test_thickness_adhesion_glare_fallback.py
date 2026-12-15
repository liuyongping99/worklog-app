# -*- coding: utf-8 -*-
r"""厚度吞色号粘连兜底单测（2026-12-15，事件 4810）。

规则:红章擦除把横版标签「0.6-014#杏色」的连字符吃掉 → OCR 输出「0.64014色」。
宽松取优正则 \d+\.\d+ 把它当合法厚度,但 golden set 严格边界
(?<![\d.])0\.6(?![\d.]) 判失败。检测到「厚度域数字.数字 + >=3 位数字」粘连时,
补跑一遍 glare 取优——glare 能读出正确的「0.6-014色」。

覆盖:
  1. 粘连命中 → 补跑 glare,glare 非粘连版本胜出
  2. 正常厚度(0.6-014 / 1.5mm / 10.6kg) → 不触发(零额外开销)
  3. glare 输出仍粘连 → 不取优,沿用原结果
  4. glare pass 异常 → 沿用原结果不抛
  5. 两出口 extract_text / extract_text_with_conf 同构
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import PaddleOCREngine, KIND_REDSTAMP


def _fake(line):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, 0.95]]]]


def _fake_lines(lines):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, 0.95]] for line in lines]]


ADHERED = ['合校', '环保HA鱼鳞布特软', '0.64014色']
GLARE_OK = ['合校', '环保HA鱼鳞布特软', '0.6-014色']


class AdhesionDetectionTests(unittest.TestCase):
    """粘连检测正则的边界。"""

    def test_adhered_detected(self):
        for line in ('0.64014色', '0.8014色', '1.0014色', '环保HA鱼鳞布特软|0.8014色'):
            with self.subTest(line=line):
                self.assertTrue(PaddleOCREngine._has_thickness_adhesion([line]))

    def test_normal_not_detected(self):
        for line in ('0.6-014色', '0.8-014色', '1.5mm', '10.6kg',
                     '厚度：0.6mm', '规格：1.0黑色', '#.004色', ''):
            with self.subTest(line=line):
                self.assertFalse(PaddleOCREngine._has_thickness_adhesion([line]))

    def test_empty_lines_safe(self):
        self.assertFalse(PaddleOCREngine._has_thickness_adhesion(None))
        self.assertFalse(PaddleOCREngine._has_thickness_adhesion([]))


class AdhesionGlareFallbackTests(unittest.TestCase):
    def _eng(self, side_effect):
        eng = PaddleOCREngine()
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(side_effect=side_effect)
        return eng

    def test_adhered_runs_glare_and_picks_clean(self):
        eng = self._eng([_fake_lines(GLARE_OK)])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        lines, _ = eng._thickness_adhesion_glare_fallback(
            list(ADHERED), [0.9] * len(ADHERED), img, eng._ocr)
        self.assertTrue(any('0.6-014' in l for l in lines), lines)
        self.assertFalse(eng._has_thickness_adhesion(lines))
        self.assertEqual(eng._ocr.ocr.call_count, 1)

    def test_normal_thickness_no_extra_pass(self):
        eng = self._eng([_fake_lines(GLARE_OK)])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        for lines in (GLARE_OK, ['1.5mm'], ['10.6kg'], ['规格：0.6-014色']):
            with self.subTest(lines=lines):
                eng._ocr.ocr.reset_mock()
                out, _ = eng._thickness_adhesion_glare_fallback(
                    list(lines), [0.9], img, eng._ocr)
                self.assertEqual(out, lines)
                self.assertEqual(eng._ocr.ocr.call_count, 0)

    def test_glare_still_adhered_keeps_original(self):
        eng = self._eng([_fake_lines(['合校', '0.64014色'])])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        lines, _ = eng._thickness_adhesion_glare_fallback(
            list(ADHERED), [0.9] * len(ADHERED), img, eng._ocr)
        self.assertEqual(lines, ADHERED)

    def test_glare_exception_keeps_original(self):
        eng = self._eng([RuntimeError('boom')])
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda img, k: img):
            lines, _ = eng._thickness_adhesion_glare_fallback(
                list(ADHERED), [0.9] * len(ADHERED), img, eng._ocr)
        self.assertEqual(lines, ADHERED)


class AdhesionOutletTests(unittest.TestCase):
    """两出口同构:redstamp 四遍输出粘连 → 第 5 遍 glare 补回干净厚度。"""

    @staticmethod
    def _engine(side_effect):
        eng = PaddleOCREngine()
        eng._ensure_model = mock.MagicMock()
        eng._resize_if_needed = mock.MagicMock(
            return_value=np.zeros((100, 100, 3), dtype=np.uint8))
        eng._deskew_resized = mock.MagicMock(
            side_effect=lambda r, k: (r, 0.0))
        eng._confirm_redstamp_kind = mock.MagicMock(side_effect=lambda k, r, p: k)
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(side_effect=side_effect)
        return eng

    def _run(self, outlet):
        # 前 4 遍 redstamp 输出粘连,第 5 遍 glare 输出干净
        passes = [_fake_lines(ADHERED)] * 4 + [_fake_lines(GLARE_OK)]
        eng = self._engine(passes)
        with mock.patch('blueprints.ocr_engine._preprocess_for_kind',
                        side_effect=lambda img, k: img), \
                mock.patch('blueprints.ocr_engine._sharpen_for_ocr',
                           side_effect=lambda img: img), \
                mock.patch('blueprints.ocr_engine._to_grayscale',
                           side_effect=lambda img: img):
            if outlet == 'text':
                text = eng.extract_text(b'x', preprocess_kind=KIND_REDSTAMP,
                                        product_name='环保HA猪皮纹')
            else:
                text, _conf = eng.extract_text_with_conf(
                    b'x', preprocess_kind=KIND_REDSTAMP,
                    product_name='环保HA猪皮纹')
        self.assertIn('0.6-014', text)
        self.assertNotIn('0.64014', text)
        self.assertEqual(eng._ocr.ocr.call_count, 5)

    def test_extract_text_uses_adhesion_fallback(self):
        self._run('text')

    def test_extract_text_with_conf_uses_adhesion_fallback(self):
        self._run('conf')


if __name__ == '__main__':
    unittest.main()
