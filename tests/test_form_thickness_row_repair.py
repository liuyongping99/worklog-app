# -*- coding: utf-8 -*-
"""普通黑/白磅布三文治「厚度行残缺」修补单测（2026-12-14，2026-12-15 扩两段）。

背景：褶皱/涂抹标签（img 2499 / 4bbe049d...）的 4 行表单里，原图分行 OCR
把「厚度：1.0mm」读成「厚度：1」甚至整行丢失，AI 比对因此判「厚度缺失/不符」。
2026-12-15 扩充：小字黑底标签（事件4768）把「0.8」读成「.08」小数点错位，
锐化救不回、放大2x 能救回。故修补链改为两段：
    原图 → 缺「厚度+小数」→ 放大2x（前）→ 锐化（后）→ 只回填厚度行

覆盖：
  1. 厚度行整行空 → 从第一段(放大)回填，品名不被污染
  2. 放大段失败 → 第二段(锐化)回填（褶皱图旧能力不丢）
  3. 放大段读成整数 → 继续锐化段
  4. 厚度已正常 → 只跑一遍，不触发任何修补
  5. repair=False（反光兜底 pass）→ 只跑一遍
  6. 两段都读不出小数 → 原结果不变（不插垃圾行）
  7. 图像不是 ndarray（解码失败回退 bytes）→ 不崩、原样返回
  8. 放大 pass 抛异常 → 锐化段仍可回填（异常不阻断整链）
"""
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from blueprints.ocr_engine import PaddleOCREngine

_PLAIN = '品名：磅布三文治'
_OK_LINE = '厚度：1.0mm'


class ThicknessRowRepairTests(unittest.TestCase):

    def _make_engine(self):
        engine = PaddleOCREngine.__new__(PaddleOCREngine)
        engine._ocr = MagicMock(name='_ocr')
        engine._wrinkle_ocr = MagicMock(name='_wrinkle_ocr')
        return engine

    def _run(self, raws, repair=True, image=None):
        """raws 按调用顺序给：raws[0]=原图结果，raws[1]=第一段结果，raws[2]=第二段结果(可选)。"""
        engine = self._make_engine()
        engine._extract_form_lines_raw = MagicMock(side_effect=raws)
        img = np.zeros((16, 16, 3), dtype=np.uint8) if image is None else image
        # 放大+锐化复合 pass / 锐化兜底都 patch 成 identity：测试只验调用顺序/回填逻辑，不依赖真实图像变换。
        with patch('blueprints.ocr_engine._upscale_for_form_ocr') as up, \
                patch('blueprints.ocr_engine._sharpen_for_ocr') as sharp:
            up.side_effect = lambda a, **kw: a
            sharp.side_effect = lambda a, **kw: a
            result = engine._extract_form_lines(img, engine._ocr, repair=repair)
        return result, engine._extract_form_lines_raw, up, sharp

    def test_missing_thickness_row_filled_by_upscale(self):
        """厚度行空 → 第一段(放大)回填，品名保持原结果（不被放大 pass 的多余「品」污染）。"""
        (lines, confs), raw, up, sharp = self._run([
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.99, 0.0, 0.98, 0.9]),
            (['品名：品磅布三文治', _OK_LINE, '手感：中性', '底布：磅布'],
             [0.99, 0.97, 0.98, 0.9]),
        ])
        self.assertEqual(raw.call_count, 2)
        up.assert_called_once()
        sharp.assert_not_called()  # 第一段命中即停，不跑锐化
        self.assertEqual(lines[0], _PLAIN, '品名必须保留原结果')
        self.assertEqual(lines[1], _OK_LINE, '空占位行应被厚度行替换，不留空行')
        self.assertEqual(len(lines), 4)
        self.assertEqual(len(confs), 4)

    def test_upscale_miss_falls_to_sharpen(self):
        """放大段读不出小数 → 第二段(锐化)回填，褶皱图旧能力不丢。"""
        (lines, _confs), raw, up, sharp = self._run([
            ([_PLAIN, '厚度：1', '手感：中性', '底布：磅布'], [0.9, 0.6, 0.9, 0.9]),
            ([_PLAIN, '厚度：1', '手感：中性', '底布：磅布'], [0.9, 0.6, 0.9, 0.9]),
            (['品名：品磅布三文治', _OK_LINE, '手感：中性', '底布：磅布'],
             [0.9, 0.95, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 3)
        up.assert_called_once()
        sharp.assert_called_once()
        self.assertEqual(lines[1], _OK_LINE)
        self.assertEqual(lines[0], _PLAIN)

    def test_integer_only_thickness_replaced(self):
        """「厚度：1」（丢小数）→ 换成放大段的「厚度：1.0mm」。"""
        (lines, _confs), raw, _up, _sharp = self._run([
            ([_PLAIN, '厚度：1', '手感：中性', '底布：磅布'], [0.9, 0.6, 0.9, 0.9]),
            (['品名：品磅布三文治', _OK_LINE, '手感：中性', '底布：磅布'],
             [0.9, 0.95, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 2)
        self.assertEqual(lines[1], _OK_LINE)
        self.assertEqual(lines[0], _PLAIN)

    def test_valid_thickness_not_retried(self):
        """厚度已是 1.2mm → 不额外跑修补 pass（性能闸门）。"""
        (lines, _confs), raw, up, sharp = self._run([
            ([_PLAIN, '厚度：1.2mm', '手感：中性', '底布：磅布'],
             [0.9, 0.9, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 1)
        up.assert_not_called()
        sharp.assert_not_called()
        self.assertEqual(lines[1], '厚度：1.2mm')

    def test_repair_disabled_single_pass(self):
        """repair=False（glare 兜底 pass 用）→ 只跑一遍。"""
        (_lines, _confs), raw, up, sharp = self._run([
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.9, 0.0, 0.9, 0.9]),
        ], repair=False)
        self.assertEqual(raw.call_count, 1)
        up.assert_not_called()
        sharp.assert_not_called()

    def test_both_passes_without_decimal_keeps_original(self):
        """两段都读不出小数 → 原样返回，不插垃圾行。"""
        (lines, _confs), raw, _up, _sharp = self._run([
            ([_PLAIN, '厚度：110', '手感：中性', '底布：磅布'], [0.9, 0.5, 0.9, 0.9]),
            ([_PLAIN, '厚度：110', '手感：中性', '底布：磅布'], [0.9, 0.5, 0.9, 0.9]),
            ([_PLAIN, '厚度：110', '手感：中性', '底布：磅布'], [0.9, 0.5, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 3)
        self.assertEqual(lines[1], '厚度：110')
        self.assertEqual(len(lines), 4)

    def test_non_array_image_safe(self):
        """解码失败回退 bytes → 不触发修补、不抛异常。"""
        (lines, _confs), raw, up, sharp = self._run([
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.9, 0.0, 0.9, 0.9]),
        ], image=b'raw-bytes')
        self.assertEqual(raw.call_count, 1)
        up.assert_not_called()
        sharp.assert_not_called()
        self.assertEqual(lines[0], _PLAIN)

    def test_upscale_exception_still_falls_to_sharpen(self):
        """放大 pass 抛异常 → 锐化段仍可回填，异常不阻断整链。"""
        engine = self._make_engine()
        # 放大 pass 抛异常 → 不消费 raw；故只有原图(第1) + 锐化(第2) 两次 raw 调用
        engine._extract_form_lines_raw = MagicMock(side_effect=[
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.9, 0.0, 0.9, 0.9]),
            (['品名：品磅布三文治', _OK_LINE, '手感：中性', '底布：磅布'],
             [0.9, 0.95, 0.9, 0.9]),
        ])
        img = np.zeros((16, 16, 3), dtype=np.uint8)
        with patch('blueprints.ocr_engine._upscale_for_form_ocr',
                   side_effect=RuntimeError('cv2 boom')), \
                patch('blueprints.ocr_engine._sharpen_for_ocr',
                      side_effect=lambda a, **kw: a):
            lines, _ = engine._extract_form_lines(img, engine._ocr)
        self.assertEqual(engine._extract_form_lines_raw.call_count, 2)
        self.assertEqual(lines[1], _OK_LINE)


if __name__ == '__main__':
    unittest.main()
