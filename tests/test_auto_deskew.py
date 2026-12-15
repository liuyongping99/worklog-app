# -*- coding: utf-8 -*-
"""自动回正（2026-12-15）：倾斜角估计 + 回正 单元测试。

覆盖：
  1) 合成横条纹（模拟文字行）倾斜 ±5°/±10° → 估角为回正角、回正后残余 ≈0；
  2) 小倾角（< SKEW_MIN_ANGLE）不回正，原样返回；
  3) 空白/非法输入安全返回 0，不抛；
  4) extract_text / extract_text_with_conf 两个出口都经过 _deskew_resized。
"""
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from blueprints.ocr.preprocess import (
    estimate_skew_angle, deskew_image, SKEW_MIN_ANGLE,
)
from blueprints.ocr_engine import PaddleOCREngine


def _bars_image(angle=0.0, size=(420, 240)):
    """白底 4 行黑条（模拟 4 行表单文字），可整体旋转 angle 度（PIL CCW 为正）。"""
    w, h = size
    arr = np.full((h, w, 3), 245, dtype=np.uint8)
    # 4 条粗横条，左右留白
    for k in range(4):
        y0 = 40 + k * 42
        arr[y0:y0 + 16, 60:w - 60] = 20
    im = Image.fromarray(arr)
    if angle:
        im = im.rotate(angle, expand=True, fillcolor=(245, 245, 245),
                       resample=Image.BICUBIC)
    return np.array(im)


class EstimateSkewAngleTests(unittest.TestCase):
    def test_horizontal_zero(self):
        a = estimate_skew_angle(_bars_image(0))
        self.assertLess(abs(a), 1.0, f'水平图估角应≈0，实际 {a}')

    def test_rotated_estimates_correction_within_1deg(self):
        for deg in (-10, -5, 5, 10):
            arr = _bars_image(deg)
            a = estimate_skew_angle(arr)
            # 回正角应与旋转角相反（符号相反、幅度相近）
            self.assertLess(abs(a + deg), 1.0,
                            f'旋转 {deg:+d}° 估角应为 {-deg:+d}° 附近，实际 {a:+.2f}°')

    def test_blank_returns_zero(self):
        blank = np.full((200, 300, 3), 250, dtype=np.uint8)
        self.assertEqual(estimate_skew_angle(blank), 0.0)

    def test_tiny_or_none_returns_zero(self):
        self.assertEqual(estimate_skew_angle(None), 0.0)
        self.assertEqual(estimate_skew_angle(np.zeros((8, 8), dtype=np.uint8)), 0.0)


class DeskewImageTests(unittest.TestCase):
    def test_large_tilt_rotated_back(self):
        arr = _bars_image(8)
        out, angle = deskew_image(arr, min_angle=SKEW_MIN_ANGLE)
        self.assertGreater(abs(angle), 1.5)
        residual = estimate_skew_angle(out)
        self.assertLess(abs(residual), 1.0, f'回正后残余 {residual:+.2f}°')

    def test_small_tilt_untouched_same_object(self):
        arr = _bars_image(0.5)
        out, angle = deskew_image(arr, min_angle=SKEW_MIN_ANGLE)
        self.assertEqual(angle, 0.0)
        self.assertIs(out, arr)

    def test_invalid_input_safe(self):
        out, angle = deskew_image(None)
        self.assertIsNone(out)
        self.assertEqual(angle, 0.0)
        gray = np.zeros((64, 64), dtype=np.uint8)
        out2, angle2 = deskew_image(gray)
        self.assertIs(out2, gray)
        self.assertEqual(angle2, 0.0)


class EngineDeskewWiringTests(unittest.TestCase):
    """两出口同构接入；且仅 form_nolines 分支执行回正（2026-12-15 收窄口径）。"""

    def test_deskew_resized_rotates_tilted_np_for_form_nolines(self):
        eng = PaddleOCREngine()
        arr = _bars_image(8)
        fixed, angle = eng._deskew_resized(arr, kind='form_nolines')
        self.assertIsNot(fixed, arr)
        self.assertGreater(abs(angle), 1.5)

    def test_deskew_resized_keeps_untouched(self):
        eng = PaddleOCREngine()
        arr = _bars_image(0)
        out, angle = eng._deskew_resized(arr, kind='form_nolines')
        self.assertIs(out, arr)
        self.assertEqual(angle, 0.0)

    def test_deskew_resized_skips_other_kinds(self):
        eng = PaddleOCREngine()
        arr = _bars_image(8)
        for kind in (None, '', 'glare', 'redstamp'):
            out, angle = eng._deskew_resized(arr, kind=kind)
            self.assertIs(out, arr, f'kind={kind!r} 不应旋转')
            self.assertEqual(angle, 0.0, f'kind={kind!r} 不应旋转')

    def _run_outlet(self, method_name, kind):
        eng = PaddleOCREngine()
        arr = _bars_image(8)
        calls = []

        def fake_deskew(img):
            calls.append(getattr(img, 'shape', None))
            return img, 0.0

        class _FakeOCR:
            def ocr(self, img, cls=True):
                return [[]]

        with patch.object(eng, '_ensure_model', return_value=None), \
             patch.object(eng, '_resize_if_needed', return_value=arr), \
             patch('blueprints.ocr_engine.deskew_image', side_effect=fake_deskew):
            eng._ocr = _FakeOCR()
            eng._wrinkle_ocr = _FakeOCR()
            fn = getattr(eng, method_name)
            fn(b'fake-bytes', preprocess_kind=kind)

        return calls

    def test_extract_text_goes_through_deskew(self):
        calls = self._run_outlet('extract_text', 'form_nolines')
        self.assertEqual(len(calls), 1, f'form_nolines 应调用 deskew_image 一次，实际 {len(calls)} 次')

    def test_extract_text_with_conf_goes_through_deskew(self):
        calls = self._run_outlet('extract_text_with_conf', 'form_nolines')
        self.assertEqual(len(calls), 1, f'form_nolines 应调用 deskew_image 一次，实际 {len(calls)} 次')

    def test_outlets_skip_deskew_for_other_kinds(self):
        for method_name in ('extract_text', 'extract_text_with_conf'):
            for kind in ('glare', 'redstamp'):
                calls = self._run_outlet(method_name, kind)
                self.assertEqual(len(calls), 0,
                                 f'{method_name} kind={kind} 不应调用 deskew_image，实际 {len(calls)} 次')


if __name__ == '__main__':
    unittest.main()
