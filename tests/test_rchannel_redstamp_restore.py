# -*- coding: utf-8 -*-
r"""R 通道红章压字恢复 + None 分支小数点丢失兜底单测（2026-12-15）。

事件 5491/5714/5614:
  1. R 通道分离:`_r_channel_for_redstamp` 取 R 通道让红章淡出、保住章下黑字;
     替换 redstamp 的灰度 pass(净开销≈0,单遍 1.72s < 灰度 1.75s)。
  2. None 分支小数点丢失兜底:输出无 数字.数字 但有 2 位整数时补跑灰度,
     灰度读到合法厚度才替换(5614 「路华里|80」→「路华里|0.8黑色」)。

覆盖:
  - R 通道提取正确(R 通道值 == 原图 R,三通道一致),异常回退原图
  - 小数点丢失检测边界:有小数不触发、纯中文不触发、2 位整数触发
  - 兜底:灰度读到厚度则替换、灰度无厚度则沿用原结果、异常回退
  - 三个 golden set 固件端到端(gate 全过)
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import PaddleOCREngine, ocr_preprocess_kind
from blueprints.ocr.preprocess import _r_channel_for_redstamp


def _fake_lines(lines):
    bbox = [[0, 0], [1, 0], [1, 1], [0, 1]]
    return [[[bbox, [line, 0.95]] for line in lines]]


class RChannelTests(unittest.TestCase):
    """R 通道提取。"""

    def test_r_channel_matches_red(self):
        rgb = np.array([[[200, 50, 30], [30, 30, 30]]], dtype=np.uint8)
        out = _r_channel_for_redstamp(rgb)
        self.assertEqual(out.shape, rgb.shape)
        np.testing.assert_array_equal(out[..., 0], rgb[..., 0])
        np.testing.assert_array_equal(out[..., 1], rgb[..., 0])
        np.testing.assert_array_equal(out[..., 2], rgb[..., 0])
        # 红章像素(200,50,30) → R=200 亮;黑字(30,30,30) → R=30 暗
        self.assertEqual(out[0, 0, 0], 200)
        self.assertEqual(out[0, 1, 0], 30)

    def test_r_channel_exception_returns_original(self):
        bad = object()  # 无 [..., 0] 索引
        out = _r_channel_for_redstamp(bad)
        self.assertIs(out, bad)


class DecimalLossDetectionTests(unittest.TestCase):
    """小数点丢失检测的边界。"""

    def test_integer_token_triggers(self):
        self.assertTrue(PaddleOCREngine._has_suspected_decimal_loss(['路华里', '80']))

    def test_has_decimal_no_trigger(self):
        self.assertFalse(PaddleOCREngine._has_suspected_decimal_loss(['路华里', '0.8黑色']))
        self.assertFalse(PaddleOCREngine._has_suspected_decimal_loss(['厚度 1.2mm']))

    def test_no_integer_no_trigger(self):
        self.assertFalse(PaddleOCREngine._has_suspected_decimal_loss(['品名', '黑色']))
        self.assertFalse(PaddleOCREngine._has_suspected_decimal_loss([]))

    def test_three_digit_no_trigger(self):
        # 3 位数(如 850 克重)不视为厚度小数点丢失
        self.assertFalse(PaddleOCREngine._has_suspected_decimal_loss(['850', '克重']))


class DecimalLossFallbackTests(unittest.TestCase):
    """小数点丢失兜底行为。"""

    def setUp(self):
        self.eng = PaddleOCREngine()
        self.img = np.zeros((20, 20, 3), dtype=np.uint8)

    def test_gray_reads_thickness_replaces(self):
        ocr = mock.Mock()
        ocr.ocr.side_effect = lambda img, cls: _fake_lines(['路华里', '0.8黑色'])
        lines, confs = self.eng._none_decimal_loss_fallback(
            ['路华里', '80'], [0.9, 0.8], self.img, ocr)
        self.assertEqual(lines, ['路华里', '0.8黑色'])

    def test_gray_no_thickness_keeps_original(self):
        ocr = mock.Mock()
        ocr.ocr.side_effect = lambda img, cls: _fake_lines(['路华里', '80'])
        lines, confs = self.eng._none_decimal_loss_fallback(
            ['路华里', '80'], [0.9, 0.8], self.img, ocr)
        self.assertEqual(lines, ['路华里', '80'])

    def test_no_trigger_no_ocr_call(self):
        ocr = mock.Mock()
        lines, confs = self.eng._none_decimal_loss_fallback(
            ['路华里', '0.8黑色'], [0.9, 0.8], self.img, ocr)
        self.assertEqual(lines, ['路华里', '0.8黑色'])
        ocr.ocr.assert_not_called()

    def test_exception_keeps_original(self):
        ocr = mock.Mock()
        ocr.ocr.side_effect = RuntimeError('boom')
        lines, confs = self.eng._none_decimal_loss_fallback(
            ['路华里', '80'], [0.9, 0.8], self.img, ocr)
        self.assertEqual(lines, ['路华里', '80'])


class GoldenFixturesTests(unittest.TestCase):
    """三条固件端到端(需要 PaddleOCR 模型,跳过若不可用)。"""

    def test_pending_fixtures_gate(self):
        import json
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        d = json.load(open(os.path.join(root, 'tests/ocr_golden_set.json'), encoding='utf-8'))
        targets = {5491, 5614, 5714}
        cases = [c for c in d['cases'] if c['event_id'] in targets]
        self.assertEqual(len(cases), 3)
        eng = PaddleOCREngine()
        try:
            eng._ensure_model()
        except Exception as e:
            self.skipTest('PaddleOCR 模型不可用: %s' % e)
            return
        for c in cases:
            pn = c['product_name']
            kind = ocr_preprocess_kind(pn)
            data = open(os.path.join(root, c['fixture']), 'rb').read()
            t1 = eng.extract_text(data, preprocess_kind=kind, product_name=pn)
            t2, _ = eng.extract_text_with_conf(data, preprocess_kind=kind, product_name=pn)
            rg = re.compile(c['expect'][0]['regex'])
            self.assertTrue(rg.search(t1), '#%s extract_text: %r' % (c['event_id'], t1))
            self.assertTrue(rg.search(t2), '#%s extract_text_with_conf: %r' % (c['event_id'], t2))


if __name__ == '__main__':
    unittest.main()
