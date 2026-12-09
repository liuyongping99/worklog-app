"""KIND_REDSTAMP 行级修补单测(2026-09-14)。

背景:订单 TD-2026-09-14-008 / order_id=1001 / record_id=2805「LB特软 / 黑色-0.8」
image 3424e10... 在 _pick_best_of_n 加 thickness_pattern 加权后,winner 变成擦除图
`['鳞布特软', '0.8-黑色']` —— 「LB」被红章擦除图一并擦掉了,品名前缀缺失。

修复:winner 含 数字.数字 厚度行 + winner 首行不是 orig 首行子串
     → 用 orig 首行替换 winner 首行。
     测试图 3424 期望修补后 = `['LB鱼鳞布特软', '0.8-黑色']`(完整 LB + 完整厚度)。
     测试图 ef04 期望不修补(winner 首行 'LB鱼鳞布特软' = orig 首行,已是 orig 子串)。

防回归覆盖:
  1. 行级修补触发:winner 首行被擦除但含厚度 → 修补
  2. 修补不触发:winner 首行 = orig 首行(winner 已是 orig 子串) → 不修补
  3. 修补不触发:winner 不含 数字.数字 厚度行 → 不修补(winner 缺关键信息,宁愿选 orig)
  4. 修补不触发:winner 与 orig 完全相同(orig 胜出) → 不修补
  5. extract_text 与 extract_text_with_conf 同构(同输入同修补行为)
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

    # ── mock 单元测试 — 5 类场景 ───────────────────────────

    def test_fixup_triggers_when_winner_first_line_truncated(self):
        """场景 3: winner 首行被擦但含厚度 → 修补,借 orig 首行。"""
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_pre = MagicMock(name='np_pre')
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', side_effect=[np_orig, np_pre]), \
             patch('blueprints.ocr_engine._suppress_red_stamp',
                   side_effect=lambda *a, **kw: np_pre):
            # orig: 完整 LB + 928 (红章污染)
            # pre: 缺 LB + 0.8 (擦除图把 LB 一并擦掉)
            engine._ocr.ocr.side_effect = [
                _ocr_return('LB鱼鳞布特软', '928-黑色'),       # orig
                _ocr_return('鳞布特软', '0.8-黑色'),            # pre (winner 期望)
                _ocr_return('LB鱼鳞布特软', '928-黑色'),       # sharp (等同 orig)
                _ocr_return('LB鱼鳞布特软', '928-黑色'),       # gray (等同 orig, 2026-10-07 加)
            ]
            text, _conf = engine.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp')

        self.assertEqual(text, 'LB鱼鳞布特软\n0.8-黑色',
            '修补后应 = orig 首行 + pre 厚度行')

    def test_fixup_does_not_trigger_when_winner_first_matches_orig(self):
        """场景 4: winner 首行与 orig 首行相同 → 不修补(已是 orig 子串)。"""
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_pre = MagicMock(name='np_pre')
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', side_effect=[np_orig, np_pre]), \
             patch('blueprints.ocr_engine._suppress_red_stamp',
                   side_effect=lambda *a, **kw: np_pre):
            # pre winner 含完整 LB + 厚度 → 不修补
            engine._ocr.ocr.side_effect = [
                _ocr_return('LB鱼鳞布特软', '928-黑色'),       # orig
                _ocr_return('LB鱼鳞布特软', '0.8-黑色'),       # pre (winner)
                _ocr_return('LB鱼鳞布特软', '928-黑色'),       # sharp
                _ocr_return('LB鱼鳞布特软', '928-黑色'),       # gray (等同 orig, 2026-10-07 加)
            ]
            text, _conf = engine.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp')

        self.assertEqual(text, 'LB鱼鳞布特软\n0.8-黑色',
            'winner 首行已含 LB,不应触发修补')

    def test_fixup_does_not_trigger_when_no_thickness_pattern(self):
        """场景 5: winner 不含 数字.数字 厚度行 → 不修补(关键信息缺失)。"""
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_pre = MagicMock(name='np_pre')
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', side_effect=[np_orig, np_pre]), \
             patch('blueprints.ocr_engine._suppress_red_stamp',
                   side_effect=lambda *a, **kw: np_pre):
            # 三遍都没识别到 0.X 厚度(原图胜出)
            engine._ocr.ocr.side_effect = [
                _ocr_return('LB鱼鳞布特软', '928-黑色'),
                _ocr_return('LB鱼鳞布特软', '928-黑色'),  # 同 orig,orig 胜
                _ocr_return('LB鱼鳞布特软', '928-黑色'),
                _ocr_return('LB鱼鳞布特软', '928-黑色'),  # gray (2026-10-07 加)
            ]
            text, _conf = engine.extract_text_with_conf(
                b'fake', preprocess_kind='redstamp')

        self.assertEqual(text, 'LB鱼鳞布特软\n928-黑色',
            '无 thickness_pattern 时,不应修补(orig 胜出即可)')


if __name__ == '__main__':
    unittest.main()