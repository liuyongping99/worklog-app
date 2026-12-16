# -*- coding: utf-8 -*-
r"""横版表格标签厚度前缀「1」纠正单测（2026-12-14）。

根因:表格竖线紧贴厚度数字左侧,被 PaddleOCR 读成数字「1」
(0.6→10.6 / 0.8→10.8 / 1.0→11.0)。_pick_best_of_n 厚度首键用 \d+\.\d+,
异常值照样命中且字符更多,反而压过正确 pass —— 故在文本出口纠正。

防回归重点:
  1. 六种合法厚度的前缀剥离全部生效
  2. 无纺布真实重量「10.6 kg」「10.6/m」不被误改
  3. 合法厚度本身与域外 1X.Y 值不变
  4. extract_text / extract_text_with_conf 两个出口同构
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import PaddleOCREngine

FIX = PaddleOCREngine._normalize_table_line_thickness


class TableLineThicknessPrefixTests(unittest.TestCase):

    def test_strips_leading_one_for_all_legal_thicknesses(self):
        cases = [
            ('规格：10.6黑色', '规格：0.6黑色'),
            ('规格：10.8白色', '规格：0.8白色'),
            ('规格：11.0黑色', '规格：1.0黑色'),
            ('规格：11.2白色软性', '规格：1.2白色软性'),
            ('规格：11.4黑色', '规格：1.4黑色'),
            ('规格：11.5黑色', '规格：1.5黑色'),
            ('厚度：10.6mm', '厚度：0.6mm'),
        ]
        for src, want in cases:
            with self.subTest(src=src):
                self.assertEqual(FIX(src), want)

    def test_eco_pangburger_real_case(self):
        """实测 image 5031 / 8647 / 8346 / 9789 的 OCR 原文。"""
        self.assertEqual(
            FIX('18P环保磅布三文治\n品名：\n10.6黑色中硬\n规格：\n[标签背景: 黑色]'),
            '18P环保磅布三文治\n品名：\n0.6黑色中硬\n规格：\n[标签背景: 黑色]')
        self.assertEqual(
            FIX('品名：\n18P磅布三文治中硬\n规格：\n11.0黑色\n[标签背景: 白色]'),
            '品名：\n18P磅布三文治中硬\n规格：\n1.0黑色\n[标签背景: 白色]')

    def test_nonwoven_real_weight_untouched(self):
        """无纺布标签真实 10.6 kg / 10.6/m 是重量/克重,不是厚度。"""
        for src in ('克重 | 9g/m² | 重量 | 10.6 kg | 幅宽 | 1500mm',
                    '克重 | /m | 10.6 | 幅宽 | 1500mm',
                    '本白 W04 克重 10.6kg 卷长 1000Y'):
            with self.subTest(src=src):
                self.assertEqual(FIX(src), src)

    def test_legal_thickness_untouched(self):
        """合法厚度 0.6/0.8/1.0/1.2/1.4/1.5 与域外 1X.Y 一律不动。"""
        for src in ('品名：磅布三文治\n厚度：0.8mm\n手感：中性',
                    '规格：1.0黑色',
                    '白色1.5M*175Y 磅布',
                    '磅布 110.6黑色',      # 多一位整数,非竖线前缀模式
                    '磅布 10.65黑色',      # 域外值
                    '规格：11.5M*175Y',    # 型号标记 M,非颜色厚度上下文
                    '磅布 10.6 kg'):
            with self.subTest(src=src):
                self.assertEqual(FIX(src), src)

    def test_none_and_empty_input(self):
        self.assertEqual(FIX(None), None)
        self.assertEqual(FIX(''), '')

    @staticmethod
    def _fake_engine(line):
        eng = PaddleOCREngine()
        # PaddleOCR 3.x 结构: result = [ [ [bbox, [text, conf]], ... ] ]
        bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
        fake = [[[bbox, [line, 0.95]]]]
        eng._ensure_model = mock.MagicMock()
        eng._resize_if_needed = mock.MagicMock(return_value=b'x')
        eng._ocr = mock.MagicMock()
        eng._ocr.ocr = mock.MagicMock(return_value=fake)
        return eng

    def test_extract_text_applies_fix(self):
        eng = self._fake_engine('规格：10.6黑色')
        text = eng.extract_text(b'x')
        self.assertIn('0.6黑色', text)
        self.assertNotIn('10.6', text)

    def test_extract_text_with_conf_applies_fix(self):
        eng = self._fake_engine('规格：11.0白色')
        text, conf = eng.extract_text_with_conf(b'x')
        self.assertIn('1.0白色', text)
        self.assertNotIn('11.0', text)
        self.assertGreater(conf, 0)

    def test_both_outputs_stay_in_sync(self):
        """两个出口对同一 OCR 结果必须给出完全一致的文本。"""
        line = '18P环保磅布三文治\n规格：10.8黑色'
        a = self._fake_engine(line).extract_text(b'x')
        b, _ = self._fake_engine(line).extract_text_with_conf(b'x')
        self.assertEqual(a, b)


class ThicknessUnitMFixTests(unittest.TestCase):
    """2026-12-16: glare/修补 pass 把厚度单位读成单个 m(#926 输出「厚度：1.2m」),
    文本出口统一补成 mm;已带 mm 或非厚度行不动。"""

    FIX_RE = PaddleOCREngine._THICK_UNIT_FIX_RE

    @classmethod
    def _fix(cls, src):
        return cls.FIX_RE.sub(r'\1mm', src)

    def test_single_m_becomes_mm(self):
        cases = [
            ('品名：磅布三文治\n厚度：1.2m\n手感：加硬',
             '品名：磅布三文治\n厚度：1.2mm\n手感：加硬'),
            ('厚度: 0.8m ', '厚度: 0.8mm '),
            ('厚度：1.2 m', '厚度：1.2mm'),
        ]
        for src, want in cases:
            with self.subTest(src=src):
                self.assertEqual(self._fix(src), want)

    def test_mm_and_other_lines_untouched(self):
        for src in ('厚度：1.2mm', '厚度：1.2', '厚度：1.2cm',
                    '规格：1.2m', '克重 9g/m²', '厚度：0.8mm\n手感：中性'):
            with self.subTest(src=src):
                self.assertEqual(self._fix(src), src)

    def test_both_outlets_apply_fix(self):
        eng_a = TableLineThicknessPrefixTests._fake_engine('厚度：1.2m')
        text = eng_a.extract_text(b'x')
        self.assertIn('厚度：1.2mm', text)
        eng_b = TableLineThicknessPrefixTests._fake_engine('厚度：1.2m')
        text_b, _conf = eng_b.extract_text_with_conf(b'x')
        self.assertEqual(text, text_b)


if __name__ == '__main__':
    unittest.main()
