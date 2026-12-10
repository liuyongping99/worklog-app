# -*- coding: utf-8 -*-
"""PaddleOCR + MiniMax 复合引擎的兜底链契约（2026-12-10 补齐看图兜底后新增）。

链路按**失败位置**分三支，任一支的行为被改动都应在这里红灯：

    ① PaddleOCR 抛异常 / 抽不出文字
         → MiniMax 多模态看原图  ─成功→ fallback_paddle_failed=True
                                 ─失败→ 原 PaddleOCR 错误（不覆盖真因）
         → 未配 MINIMAX_API_KEY ─→ 原 PaddleOCR 错误 / 空结果
    ② PaddleOCR 成功 → MiniMax 文本结构化 ─失败→ DeepSeek 文本（同一份 ocr_text）
    ③ MiniMax 与 DeepSeek 都失败 → 返回 MiniMax 错误 + ocr_text

两条最容易被后续重构破坏的性质：
    A. **兜底失败不得覆盖真因** —— MiniMax 的 429/401 不能变成用户看到的报错。
    B. **降级不重跑 PaddleOCR** —— DeepSeek 收到的是①抽好的同一份文本，不是重抽。
"""
import unittest
from unittest.mock import MagicMock

from blueprints.ocr.engines.paddle_minimax import PaddleOCRMiniMaxEngine


OCR_TEXT = 'OCR第1行：A 产品 10支 1642.5'


def _engine(minimax_key='sk-real-key'):
    """绕过 __init__ 的重构造（避免拉起 PaddleOCR 模型），直接注入 mock 依赖。"""
    eng = PaddleOCRMiniMaxEngine.__new__(PaddleOCRMiniMaxEngine)
    eng._minimax = MagicMock(name='MiniMaxEngine')
    eng._minimax.API_KEY = minimax_key
    eng._deepseek = MagicMock(name='DeepSeekEngine')
    return eng


def _mx_ok(items=None):
    return {
        'success': True,
        'items': items if items is not None else [{'name': 'A', 'quantity': 1642.5}],
        'doc_number': 'D001',
        'customer_name': '客户甲',
    }


class PaddleBrokenBranchTests(unittest.TestCase):
    """① PaddleOCR 这一层挂掉：看图兜底。"""

    def test_paddle_raises_rescued_by_minimax_vision(self):
        eng = _engine()
        eng._deepseek._ocr_image.side_effect = RuntimeError('paddle boom')
        eng._minimax.recognize.return_value = _mx_ok()

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertTrue(r['success'])
        self.assertEqual(r['doc_number'], 'D001')
        # 审计标记必须齐：前端据此告知"复合引擎实际走的是看图"
        self.assertTrue(r['fallback_paddle_failed'])
        self.assertEqual(r['original_engine'], 'paddleocr_minimax')
        self.assertEqual(r['ocr_text'], '')  # 看图路径无 OCR 原文，字段仍需存在
        eng._minimax.recognize.assert_called_once_with(b'PNGDATA', 'a.png')
        # 不能越权再走文本路径（此时压根没有文本）
        eng._minimax.recognize_text.assert_not_called()
        eng._deepseek.recognize_text.assert_not_called()

    def test_paddle_empty_rescued_by_minimax_vision(self):
        eng = _engine()
        eng._deepseek._ocr_image.return_value = ''
        eng._minimax.recognize.return_value = _mx_ok()

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertTrue(r['success'])
        self.assertEqual(len(r['items']), 1)
        self.assertTrue(r['fallback_paddle_failed'])
        eng._minimax.recognize.assert_called_once()

    def test_paddle_raises_and_minimax_unconfigured_keeps_paddle_error(self):
        eng = _engine(minimax_key='')
        eng._deepseek._ocr_image.side_effect = RuntimeError('paddle boom')

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertFalse(r['success'])
        self.assertIn('PaddleOCR 失败', r['error'])
        self.assertNotIn('MiniMax', r['error'])
        eng._minimax.recognize.assert_not_called()

    def test_paddle_raises_and_minimax_fails_keeps_paddle_error(self):
        """性质 A：MiniMax 的错误不得顶替真实病因。"""
        eng = _engine()
        eng._deepseek._ocr_image.side_effect = RuntimeError('paddle boom')
        eng._minimax.recognize.return_value = {
            'success': False, 'error': 'MiniMax 调用频率过高（429）', 'hint': ''}

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertFalse(r['success'])
        self.assertIn('PaddleOCR 失败', r['error'])
        self.assertNotIn('429', r['error'])

    def test_paddle_raises_and_minimax_raises_keeps_paddle_error(self):
        eng = _engine()
        eng._deepseek._ocr_image.side_effect = RuntimeError('paddle boom')
        eng._minimax.recognize.side_effect = RuntimeError('mx boom')

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertFalse(r['success'])
        self.assertIn('PaddleOCR 失败', r['error'])
        self.assertNotIn('mx boom', r['error'])

    def test_paddle_empty_and_minimax_unconfigured_returns_empty_result(self):
        """历史行为保留：抽不出文字且无兜底 → 空结果，而不是报错。"""
        eng = _engine(minimax_key='')
        eng._deepseek._ocr_image.return_value = ''

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertTrue(r['success'])
        self.assertEqual(r['items'], [])
        self.assertEqual(r['ocr_text'], '')
        eng._minimax.recognize.assert_not_called()


class TextChainBranchTests(unittest.TestCase):
    """②③ Paddle 成功之后的文本链（原有行为，防回归）。"""

    def test_minimax_text_failure_falls_back_to_deepseek_with_same_text(self):
        eng = _engine()
        eng._deepseek._ocr_image.return_value = OCR_TEXT
        eng._minimax.recognize_text.return_value = {
            'success': False, 'error': 'MiniMax 响应被截断(AI 推理超出预算)'}
        eng._deepseek.recognize_text.return_value = _mx_ok()

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertTrue(r['success'])
        self.assertTrue(r['fallback_minimax_failed'])
        self.assertEqual(r['original_engine'], 'paddleocr_minimax')
        # 性质 B：喂给 DeepSeek 的是同一份文本，不是重抽；且必须 ocr_mode=True
        # （与 MiniMax 共用同一份并集提示词，见 test_ocr_text_prompt_parity.py）
        eng._deepseek.recognize_text.assert_called_once_with(OCR_TEXT, ocr_mode=True)
        self.assertEqual(r['ocr_text'], OCR_TEXT)
        # PaddleOCR 只跑一次
        self.assertEqual(eng._deepseek._ocr_image.call_count, 1)
        # 文本链失败不能跳去看图（看图是①支专属）
        eng._minimax.recognize.assert_not_called()

    def test_minimax_text_success_does_not_touch_deepseek(self):
        eng = _engine()
        eng._deepseek._ocr_image.return_value = OCR_TEXT
        eng._minimax.recognize_text.return_value = _mx_ok()

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertTrue(r['success'])
        self.assertEqual(r['ocr_text'], OCR_TEXT)
        self.assertNotIn('fallback_minimax_failed', r)
        eng._deepseek.recognize_text.assert_not_called()
        eng._minimax.recognize.assert_not_called()

    def test_both_fail_returns_minimax_error(self):
        eng = _engine()
        eng._deepseek._ocr_image.return_value = OCR_TEXT
        eng._minimax.recognize_text.return_value = {
            'success': False, 'error': 'MiniMax 返回格式无法解析', 'hint': ''}
        eng._deepseek.recognize_text.return_value = {
            'success': False, 'error': 'DeepSeek 也失败', 'hint': ''}

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertFalse(r['success'])
        self.assertIn('MiniMax', r['error'])   # 主路径错误优先
        self.assertEqual(r['ocr_text'], OCR_TEXT)

    def test_deepseek_fallback_raises_returns_minimax_error_with_text(self):
        eng = _engine()
        eng._deepseek._ocr_image.return_value = OCR_TEXT
        eng._minimax.recognize_text.return_value = {
            'success': False, 'error': 'MiniMax 401', 'hint': ''}
        eng._deepseek.recognize_text.side_effect = RuntimeError('ds boom')

        r = eng.recognize(b'PNGDATA', 'a.png')

        self.assertFalse(r['success'])
        self.assertIn('MiniMax 401', r['error'])
        self.assertEqual(r['ocr_text'], OCR_TEXT)


if __name__ == '__main__':
    unittest.main()
