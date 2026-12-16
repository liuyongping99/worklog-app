# -*- coding: utf-8 -*-
"""白标签 ROI 定位 / 标签感知倾角估计 / 合并纠错 / 回正回退（2026-12-16，事件 5337）。

覆盖：
  1) 深色背景 + 白标签：_detect_label_region/_text_roi 定位纸面内文字区，
     不退化为全图（旧逻辑 gray<80 把深色背景当文字）；
  2) 同上合成图 ~5° 倾斜：estimate_skew_angle 估出回正角（旧逻辑会被背景/
     高光带偏）；
  3) _merge_form_candidates：`2m` 不再靠厚度加分胜过 `1.2mm`；
  4) _merge_form_candidates：品名候选命中产品词典者优先于长噪声串；
  5) _reorder_by_value：竖向粘连噪声「名度感布」不再抢走底布；
  6) extract_text / extract_text_with_conf 同构：回正后厚度行无小数 →
     退回未回正原图重跑并采用含小数厚度的结果。
"""
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image

from blueprints.ocr.preprocess import (
    _detect_label_region, _text_roi, estimate_skew_angle, deskew_image,
    SKEW_MIN_ANGLE,
)
from blueprints.ocr.text_parse import _reorder_by_value
from blueprints.ocr_engine import PaddleOCREngine


def _dark_bg_label_image(angle=0.0, size=(480, 360)):
    """深蓝背景 + 白色标签 + 4 行黑条（模拟磅布标签）。"""
    w, h = size
    arr = np.full((h, w, 3), 25, dtype=np.uint8)
    arr[..., 1] = 45
    arr[..., 2] = 75
    im = Image.fromarray(arr)
    # 白标签（占画面约 45%），4 行由离散小字块组成（近似字符连通域）
    lbl = Image.new('RGB', (300, 160), (240, 240, 238))
    from PIL import ImageDraw
    d = ImageDraw.Draw(lbl)
    for k in range(4):
        y0 = 20 + k * 34
        for c in range(7):
            x0 = 25 + c * 36
            d.rectangle([x0, y0, x0 + 14, y0 + 12], fill=(20, 20, 20))
    im.paste(lbl, (90, 100))
    if angle:
        im = im.rotate(angle, expand=True, fillcolor=(25, 45, 75),
                       resample=Image.BICUBIC)
    return np.array(im)


class LabelRoiAndSkewTests(unittest.TestCase):
    def test_label_roi_not_full_image_on_dark_background(self):
        arr = _dark_bg_label_image(0)
        g = (0.299 * arr[..., 0] + 0.587 * arr[..., 1]
             + 0.114 * arr[..., 2]).astype(np.uint8)
        roi, blob = _detect_label_region(g, margin=0)
        self.assertIsNotNone(roi, '应定位到白色标签纸面')
        y0, y1, x0, x1 = roi
        h, w = g.shape
        ratio = (y1 - y0) * (x1 - x0) / float(h * w)
        self.assertLess(ratio, 0.8, f'ROI 应明显小于全图，实际占比 {ratio:.2f}')
        self.assertGreater(ratio, 0.1)
        # _text_roi 应裁到纸面内文字（含 4 行黑条），不是全图
        tr = _text_roi(g, margin=10)
        self.assertLess(tr[1] - tr[0], h * 0.95)
        self.assertLess((tr[1] - tr[0]) * (tr[3] - tr[2]) / float(h * w), 0.6)

    def test_dark_bg_tilted_label_estimates_skew(self):
        arr = _dark_bg_label_image(-6.0)   # PIL 逆时针 -6° = 顺时针 6°
        a = estimate_skew_angle(arr)
        self.assertLess(abs(a - 6.0), 1.2,
                        f'应估出约 +6° 回正角，实际 {a:+.2f}°')
        out, applied = deskew_image(arr, min_angle=SKEW_MIN_ANGLE)
        self.assertGreater(abs(applied), 1.5)
        residual = estimate_skew_angle(out)
        self.assertLess(abs(residual), 1.2,
                        f'回正后残余 {residual:+.2f}°')


class MergeAndReorderFixTests(unittest.TestCase):
    def test_merge_ignores_bare_m_unit_for_thickness_score(self):
        lines, _ = PaddleOCREngine._merge_form_candidates(
            ['品名：磅布三文治', '厚度：2m', '手感：中性', '底布：磅布'],
            [0.99, 0.99, 0.99, 0.99],
            ['品名：磅布三文治', '厚度：1.2mm', '手感：中性', '底布：磅布'],
            [0.99, 0.80, 0.99, 0.99],
        )
        self.assertEqual(lines[1], '厚度：1.2mm',
                         f'1.2mm 应胜过 2m，实际 {lines}')

    def test_merge_prefers_known_product_name_over_noise(self):
        with patch('blueprints.ocr_engine._PRODUCT_NAME_FREQ',
                   [('黑磅布三文治', 50)]), \
             patch('blueprints.ocr_engine._load_product_names',
                   return_value=['黑磅布三文治']):
            lines, _ = PaddleOCREngine._merge_form_candidates(
                ['品名：磅布三文治', '厚度：0.8mm', '手感：中性', '底布：磅布'],
                [0.99, 0.99, 0.99, 0.99],
                ['品名：崂州二文石磅布三文治', '厚度：0.8mm',
                 '手感：中性', '底布：磅布'],
                [0.99, 0.99, 0.99, 0.99],
            )
            self.assertEqual(lines[0], '品名：磅布三文治',
                             f'应选词典内的干净品名，实际 {lines}')

    def test_reorder_drops_vertical_prefix_junk(self):
        lines = ['品名：磅布三文治', '厚度：0.8mm', '手感：中性', '底布：名度感布', '磅布']
        out = _reorder_by_value(lines)
        self.assertEqual(out[3], '底布：磅布', f'底布应保留磅布，实际 {out}')


class UndeskewFallbackTests(unittest.TestCase):
    def _make_engine(self):
        eng = PaddleOCREngine.__new__(PaddleOCREngine)
        eng._ocr = MagicMock(name='_ocr')
        eng._wrinkle_ocr = MagicMock(name='_wrinkle_ocr')
        return eng

    def _run_outlet(self, method_name):
        eng = self._make_engine()
        arr = np.zeros((120, 80, 3), dtype=np.uint8)
        calls = []

        def fake_deskew(img):
            return img, 3.0

        def fake_form_lines(img, ocr, bg_color=None, repair=True):
            calls.append(1)
            if len(calls) == 1:   # 回正图：厚度无小数
                return (['品名：磅布三文治', '厚度：1', '手感：中性', '底布：磅布'],
                        [0.99, 0.97, 0.99, 0.99])
            return (['品名：磅布三文治', '厚度：1.2mm', '手感：中性', '底布：磅布'],
                    [0.99, 0.99, 0.99, 0.99])

        with patch.object(eng, '_ensure_model', return_value=None), \
             patch.object(eng, '_resize_if_needed', return_value=arr), \
             patch.object(eng, '_extract_form_lines', side_effect=fake_form_lines), \
             patch('blueprints.ocr_engine.deskew_image', side_effect=fake_deskew), \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'), \
             patch('blueprints.ocr_engine._suppress_glare',
                   side_effect=lambda img: img):
            fn = getattr(eng, method_name)
            out = fn(b'fake-bytes', preprocess_kind='form_nolines')

        text = out[0] if isinstance(out, tuple) else out
        return text, calls

    def test_both_outlets_fallback_to_raw_undeskewed(self):
        for method in ('extract_text', 'extract_text_with_conf'):
            text, calls = self._run_outlet(method)
            self.assertIn('厚度：1.2mm', text,
                          f'{method} 应回退未回正原图读到 1.2mm，实际 {text!r}')
            self.assertEqual(len(calls), 2,
                             f'{method} 应跑回正图+原图两次，实际 {len(calls)} 次')


if __name__ == '__main__':
    unittest.main()
