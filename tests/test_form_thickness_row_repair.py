# -*- coding: utf-8 -*-
"""普通黑/白磅布三文治「厚度行残缺」修补单测（2026-12-14）。

背景：褶皱/涂抹标签（img 2499 / 4bbe049d...）的 4 行表单里，原图分行 OCR
把「厚度：1.0mm」读成「厚度：1」甚至整行丢失，AI 比对因此判「厚度缺失/不符」。
实测同一张图 `_sharpen_for_ocr` pass 能稳定读回「厚度：1.0mm」，但该 pass 会把
品名读成「品名：品磅布三文治」（多一个「品」）。

修复：`_extract_form_lines` 门面 —— 仅当结果里没有任何「厚度 + 小数」形态时，
追加一次锐化 pass，并**只回填厚度那一行**，其余行保留原结果。

覆盖：
  1. 厚度行整行空 → 从锐化 pass 回填（品名不被污染）
  2. 厚度行被读成整数「厚度：1」→ 替换为带小数的行
  3. 厚度已正常（1.2mm）→ 只跑一遍，不触发锐化
  4. repair=False（反光兜底 pass）→ 只跑一遍
  5. 锐化 pass 也读不出小数 → 原结果不变（不插垃圾行）
  6. 图像不是 ndarray（解码失败回退 bytes）→ 不崩、原样返回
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
        engine = self._make_engine()
        engine._extract_form_lines_raw = MagicMock(side_effect=raws)
        img = np.zeros((16, 16, 3), dtype=np.uint8) if image is None else image
        with patch('blueprints.ocr_engine._sharpen_for_ocr',
                   side_effect=lambda a, **kw: a):
            return engine._extract_form_lines(img, engine._ocr, repair=repair), \
                engine._extract_form_lines_raw

    def test_missing_thickness_row_filled(self):
        """厚度行整行空 → 回填，品名保持原结果（不被锐化 pass 的多余「品」污染）。"""
        (lines, confs), raw = self._run([
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.99, 0.0, 0.98, 0.9]),
            (['品名：品磅布三文治', _OK_LINE, '手感：中性', '底布：磅布'],
             [0.99, 0.97, 0.98, 0.9]),
        ])
        self.assertEqual(raw.call_count, 2)
        self.assertEqual(lines[0], _PLAIN, '品名必须保留原结果')
        self.assertEqual(lines[1], _OK_LINE, '空占位行应被厚度行替换，不留空行')
        self.assertEqual(len(lines), 4)
        self.assertEqual(len(confs), 4)

    def test_integer_only_thickness_replaced(self):
        """「厚度：1」（丢小数）→ 换成本次锐化 pass 的「厚度：1.0mm」。"""
        (lines, _confs), raw = self._run([
            ([_PLAIN, '厚度：1', '手感：中性', '底布：磅布'], [0.9, 0.6, 0.9, 0.9]),
            (['品名：品磅布三文治', _OK_LINE, '手感：中性', '底布：磅布'],
             [0.9, 0.95, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 2)
        self.assertEqual(lines[1], _OK_LINE)
        self.assertEqual(lines[0], _PLAIN)

    def test_valid_thickness_not_retried(self):
        """厚度已是 1.2mm → 不额外跑锐化 pass（性能闸门）。"""
        (lines, _confs), raw = self._run([
            ([_PLAIN, '厚度：1.2mm', '手感：中性', '底布：磅布'],
             [0.9, 0.9, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 1)
        self.assertEqual(lines[1], '厚度：1.2mm')

    def test_repair_disabled_single_pass(self):
        """repair=False（glare 兜底 pass 用）→ 只跑一遍。"""
        (_lines, _confs), raw = self._run([
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.9, 0.0, 0.9, 0.9]),
        ], repair=False)
        self.assertEqual(raw.call_count, 1)

    def test_sharp_pass_without_decimal_keeps_original(self):
        """锐化 pass 也读不出小数 → 原样返回，不插垃圾行。"""
        (lines, _confs), raw = self._run([
            ([_PLAIN, '厚度：110', '手感：中性', '底布：磅布'], [0.9, 0.5, 0.9, 0.9]),
            ([_PLAIN, '厚度：110', '手感：中性', '底布：磅布'], [0.9, 0.5, 0.9, 0.9]),
        ])
        self.assertEqual(raw.call_count, 2)
        self.assertEqual(lines[1], '厚度：110')
        self.assertEqual(len(lines), 4)

    def test_non_array_image_safe(self):
        """解码失败回退 bytes → 不触发锐化、不抛异常。"""
        (lines, _confs), raw = self._run([
            ([_PLAIN, '', '手感：中性', '底布：磅布'], [0.9, 0.0, 0.9, 0.9]),
        ], image=b'raw-bytes')
        self.assertEqual(raw.call_count, 1)
        self.assertEqual(lines[0], _PLAIN)


if __name__ == '__main__':
    unittest.main()
