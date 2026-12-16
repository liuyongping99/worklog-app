"""KIND_REDSTAMP 单遍 R 通道 OCR 契约单测（2026-12-15 收敛）。

背景:
  2026-12-15 实测 49 张白名单样本:四遍取优(原图/擦除/锐化/灰度) 43/49,
  纯 R 通道单遍 47/49,且 0 例「四遍对、R 错」。四遍取优的 _pick_best_of_n
  首键 \\d+\\.\\d+ 不查边界,把 10.8/6.6 当合法厚度,字符更长反而胜出
  → 事件 #5778(图 10894)漏判。故收敛为 R 通道单遍 + 缺厚度时锐化窄兜底。

    1. redstamp 主路径只跑 1 遍 OCR,输入为 R 通道图
    2. R 通道无「数字.数字」厚度 → 补跑锐化兜底,锐化有厚度才替换
    3. R 通道已有厚度 → 不补跑锐化(零额外开销)
    4. 非 redstamp 路径只调一次 OCR
"""
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from blueprints.ocr_engine import PaddleOCREngine


def _ocr_return(*texts):
    """构造 PaddleOCR `ocr()` 返回值, 每个 text 是 (text, confidence) 元组。"""
    return [[[[0, 0], [t, 0.95]] for t in texts]]


class RedstampSinglePassTests(unittest.TestCase):
    """redstamp 单遍 R 通道契约 — 4 项覆盖。"""

    def _make_engine(self, side_effect):
        engine = PaddleOCREngine()
        engine._ensure_model = MagicMock()
        engine._resize_if_needed = MagicMock(
            return_value=np.zeros((100, 100, 3), dtype=np.uint8))
        engine._ocr = MagicMock(name='_ocr')
        engine._ocr.ocr = MagicMock(side_effect=side_effect)
        return engine

    def test_redstamp_single_pass_uses_r_channel(self):
        """场景 1:redstamp 主路径只跑 1 遍 OCR,且输入走 R 通道。"""
        eng = self._make_engine([_ocr_return('品名：纯胶', '规格：0.6黑色')])
        with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                   return_value=(0.08, True)), \
                patch('blueprints.ocr_engine._r_channel_for_redstamp',
                      side_effect=lambda img: img) as mock_r:
            text, _conf = eng.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp', product_name='纯胶')
        self.assertIn('0.6黑色', text)
        self.assertEqual(eng._ocr.ocr.call_count, 1,
                         'redstamp 已收敛为单遍,不应再跑多遍取优')
        self.assertEqual(mock_r.call_count, 1, '单遍输入必须来自 R 通道')

    def test_redstamp_missing_thickness_falls_back_to_sharp(self):
        """场景 2:R 无厚度 → 补跑锐化,锐化有厚度时替换。"""
        eng = self._make_engine([
            _ocr_return('品名：纯胶', '规格：黑色'),        # R 通道丢厚度
            _ocr_return('品名：纯胶', '规格：0.6黑色'),     # 锐化兜底
        ])
        with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                   return_value=(0.08, True)):
            text, _conf = eng.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp', product_name='纯胶')
        self.assertIn('0.6黑色', text,
                      '锐化兜底读出厚度,应替换 R 通道无厚度结果')
        self.assertEqual(eng._ocr.ocr.call_count, 2,
                         'R 单遍 + 缺厚度时锐化兜底各 1 遍')

    def test_extract_text_missing_thickness_falls_back_to_sharp(self):
        """场景 2b:extract_text 出口同样走锐化兜底(两出口同构)。"""
        eng = self._make_engine([
            _ocr_return('品名：纯胶', '规格：黑色'),
            _ocr_return('品名：纯胶', '规格：0.6黑色'),
        ])
        with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                   return_value=(0.08, True)):
            text = eng.extract_text(
                b'fake', preprocess_kind='redstamp', product_name='纯胶')
        self.assertIn('0.6黑色', text)
        self.assertEqual(eng._ocr.ocr.call_count, 2)

    def test_redstamp_with_thickness_no_extra_sharp(self):
        """场景 3:R 已有厚度 → 不补跑锐化(零额外开销)。"""
        eng = self._make_engine([_ocr_return('品名：纯胶', '规格：0.6黑色')])
        with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                   return_value=(0.08, True)):
            text, _conf = eng.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp', product_name='纯胶')
        self.assertIn('0.6黑色', text)
        self.assertEqual(eng._ocr.ocr.call_count, 1,
                         'R 通道已读出厚度,不应再补跑锐化')

    def test_non_redstamp_path_does_not_call_twice(self):
        """场景 4:非 redstamp 路径(None / glare)只调一次 OCR。"""
        engine = self._make_engine([_ocr_return('hello')])
        for kind in (None, 'glare'):
            with self.subTest(kind=kind):
                engine._ocr.ocr.reset_mock()
                engine._ocr.ocr.side_effect = [_ocr_return('hello')]
                with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                           return_value=(0.0002, False)):
                    engine.extract_text_with_conf(b'fake', preprocess_kind=kind)
                self.assertEqual(engine._ocr.ocr.call_count, 1,
                    f'preprocess_kind={kind!r} 应只调一次 ocr, '
                    f'实际 {engine._ocr.ocr.call_count} 次')


if __name__ == '__main__':
    unittest.main()
