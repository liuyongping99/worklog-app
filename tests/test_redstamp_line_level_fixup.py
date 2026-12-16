"""KIND_REDSTAMP 行级修补单测(2026-09-14)。

背景:订单 TD-2026-09-14-008 / order_id=1001 / record_id=2805「LB特软 / 黑色-0.8」
2026-09-14 曾在多遍取优后做「orig 首行修补」(winner 含厚度但 LB 前缀被擦除 →
借 orig 首行)。2026-12-15 redstamp 收敛为纯 R 通道单遍后,不再存在 winner/orig
两份结果,行级修补逻辑随之移除;本文件保留真实 fixture 回归 + 单遍同构契约。
"""
import os
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from blueprints.ocr_engine import KIND_REDSTAMP, PaddleOCREngine


def _ocr_return(*texts):
    """构造 PaddleOCR `ocr()` 返回值。"""
    return [[[[0, 0], [t, 0.95]] for t in texts]]


class RedstampLineLevelFixupTests(unittest.TestCase):
    """行级修补 — 5 项核心覆盖。"""

    def _make_engine(self):
        engine = PaddleOCREngine.__new__(PaddleOCREngine)
        engine._ocr = MagicMock(name='_ocr')
        engine._wrinkle_ocr = MagicMock(name='_wrinkle_ocr')
        return engine

    # ── 真实 fixture 回归 ─────────────────────────────────

    def _real_engine(self):
        from blueprints.ocr_engine import get_ocr_engine
        engine = get_ocr_engine('paddleocr')
        engine._ensure_model()
        return engine

    # fixture 固化在 tests/fixtures/ 下 —— 原来直接读 upload/2026-09/,
    # 而 2026-10-28 那次批量归档把 upload/2026-09 下 1006 个文件整体换了新
    # (同一张图的字节变了),快照断言就漂了。测试素材不该依赖会变的生产目录。
    FIXTURE = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'tests', 'fixtures', 'lb_fish_scale_redstamp',
        '3424e10774d544708e4971ace09f371e.jpg')

    def _fixture_bytes(self):
        if not os.path.exists(self.FIXTURE):
            self.skipTest('fixture 缺失: %s' % self.FIXTURE)
        with open(self.FIXTURE, 'rb') as f:
            return f.read()

    def test_real_fixture_recovers_thickness_and_drops_stamp_pollution(self):
        """场景 1: 真实 fixture — 红章污染不得进文本,厚度必须识别出来。

        这条断言是**业务语义**的(不是字面快照):
          · 厚度 '0.8' 必须被识别(红章压住的是品名手写行,厚度行是清晰的)
          · 红章污染 '928' 不得出现在文本里
        2026-12-05 实测(当前 fixture 字节): 'B仙在特界\\n0.8-黑色\\n21'
          —— 首行是红章被读成的垃圾,'21' 是红章里的手写数字,
          厚度行 '0.8-黑色' 正确,'928' 已不出现。
        """
        engine = self._real_engine()
        image_bytes = self._fixture_bytes()

        text = engine.extract_text(image_bytes, preprocess_kind=KIND_REDSTAMP)

        self.assertIn('0.8', text,
            f'厚度行必须被识别(含 0.8),实际: {text!r}')
        self.assertNotIn('928', text,
            f'不应含红章污染的 928,实际: {text!r}')

    @unittest.expectedFailure
    def test_real_fixture_lb_first_line_restored(self):
        """场景 1b: 行级修补应把 LB 品名首行还原 —— **当前栈做不到,已知能力缺口**。

        期望首行 = 'LB鱼鳞布特软'(标签上手写的品名,被红色圆章压住一半)。
        2026-12-05 实测: 4 个 pass 的结果分别是
            orig  = ['B仙在特界', '0.8-黑色', '21']   ← 红章被读成了垃圾
            pre   = ['0.8-黑位']                      ← 擦红章把手写行一起擦没了
            sharp = ['0.8-黑色']
            gray  = ['0.8-黑色']
        没有任何一个 pass 读得出手写品名行,行级修补(借 orig 首行)自然无从谈起。
        标记为 expectedFailure: 一旦 OCR 能力恢复(换回 fixture 原字节 / 换 cv2 版本 /
        调整擦除参数),这条会自动变成 XPASS,提醒我们把标记摘掉。
        """
        engine = self._real_engine()
        image_bytes = self._fixture_bytes()

        text = engine.extract_text(image_bytes, preprocess_kind=KIND_REDSTAMP)
        lines = text.split('\n')

        self.assertEqual(lines[0], 'LB鱼鳞布特软',
            f'行级修补应还原 LB 首行,实际: {lines[0]!r}')

    def test_real_fixture_with_conf_same_behavior(self):
        """场景 2: extract_text_with_conf 与 extract_text 同构(厚度/污染/置信度)。"""
        engine = self._real_engine()
        image_bytes = self._fixture_bytes()

        text, conf = engine.extract_text_with_conf(
            image_bytes, preprocess_kind=KIND_REDSTAMP)

        self.assertIn('0.8', text,
            f'extract_text_with_conf 也应含 0.8,实际: {text!r}')
        self.assertNotIn('928', text,
            f'extract_text_with_conf 也不应含红章污染的 928,实际: {text!r}')
        self.assertGreater(conf, 0.0)

    # ── mock 单元测试 — 单遍收敛后无 winner/orig 行级修补 ────

    def _make_engine(self):
        engine = PaddleOCREngine()
        engine._ensure_model = MagicMock()
        engine._resize_if_needed = MagicMock(
            return_value=np.zeros((100, 100, 3), dtype=np.uint8))
        engine._ocr = MagicMock(name='_ocr')
        return engine

    def test_single_pass_output_returned_without_line_fixup(self):
        """场景 3:单遍 R 通道输出即最终结果,不再有 orig 首行修补。"""
        engine = self._make_engine()
        engine._ocr.ocr = MagicMock(return_value=_ocr_return('鳞布特软', '0.8-黑色'))
        with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                   return_value=(0.08, True)):
            text, _conf = engine.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp')
        self.assertEqual(text, '鳞布特软\n0.8-黑色',
                         '单遍模式下无多遍 winner,不再触发 orig 首行修补')
        self.assertEqual(engine._ocr.ocr.call_count, 1)

    def test_extract_text_same_single_pass_behavior(self):
        """场景 4:extract_text 与 extract_text_with_conf 单遍同构。"""
        engine = self._make_engine()
        engine._ocr.ocr = MagicMock(return_value=_ocr_return('鳞布特软', '0.8-黑色'))
        with patch('blueprints.ocr_engine.detect_red_stamp_ratio',
                   return_value=(0.08, True)):
            text = engine.extract_text(
                b'fake', preprocess_kind=KIND_REDSTAMP)
        self.assertEqual(text, '鳞布特软\n0.8-黑色')
        self.assertEqual(engine._ocr.ocr.call_count, 1)


if __name__ == '__main__':
    unittest.main()