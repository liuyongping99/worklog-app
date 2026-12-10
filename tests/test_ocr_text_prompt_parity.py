# -*- coding: utf-8 -*-
"""OCR 文字喂给 MiniMax 与 DeepSeek 必须是**同一份**提示词（2026-12-10）。

背景：
    复合引擎（PaddleOCR + MiniMax）主路径调 `MiniMaxEngine.recognize_text`，
    失败降级 `DeepSeekEngine.recognize_text(ocr_mode=True)`。两者吃的是同一份
    PaddleOCR 文字，提示词一旦分叉，降级就换了一套拆分规则 —— 用户看到的 items
    会因为"这张图是哪个模型答的"而不同。

改造前实测：
    MiniMax 用的是 `STRUCT_PROMPT`（图片版，5757 字符，含表格行对齐）
    DeepSeek 用的是 `TEXT_STRUCT_PROMPT`（自由文本版，3041 字符，含品名拆分规则）
    → 两套规则几乎不相交，且 DeepSeek 还独占候选清单 + 用户累积补充。

本文件锁四条性质：
    A. 同一份 OCR 文本，两引擎产出的 prompt **逐字节相同**。
    B. 并集必须包含表格行对齐 + 严禁编造 + 数据一致性约束。
    C. 自由文本专属的三段**故意不并入**（与表格列对齐冲突），不得日后误加。
    D. 入库页「粘贴文本」入口（ocr_mode=False）仍走自由文本提示词，不受影响。
"""
import unittest
from unittest.mock import MagicMock, patch

OCR_SAMPLE = (
    'OCR第1行：环保三文治 1.0黑双 码 2001 58支\n'
    'OCR第2行：纯胶 1.2黑软 码 3504 96支\n'
)


def _fake_response():
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].finish_reason = 'stop'
    resp.choices[0].message.content = '{"items":[]}'
    return resp


def capture_prompt(fn):
    """执行 fn，返回它实际发给 LLM 的 prompt 字符串。"""
    captured = {}

    def _create(**kwargs):
        captured['prompt'] = kwargs['messages'][0]['content']
        return _fake_response()

    with patch('openai.OpenAI') as MockOpenAI:
        client = MagicMock()
        MockOpenAI.return_value = client
        client.chat.completions.create.side_effect = _create
        fn()
    return captured['prompt']


def minimax_prompt(text=OCR_SAMPLE):
    from blueprints.ocr.engines.minimax import MiniMaxEngine
    with patch.object(MiniMaxEngine, 'API_KEY', 'sk-test-parity'):
        return capture_prompt(lambda: MiniMaxEngine().recognize_text(text))


def deepseek_prompt(text=OCR_SAMPLE, ocr_mode=True):
    from blueprints.ocr.engines.deepseek import DeepSeekEngine
    with patch.object(DeepSeekEngine, 'API_KEY', 'sk-test-parity'):
        return capture_prompt(
            lambda: DeepSeekEngine().recognize_text(text, ocr_mode=ocr_mode))


class OcrPromptParityTests(unittest.TestCase):
    """性质 A：两引擎对同一份 OCR 文本发出同一份提示词。"""

    def test_prompts_are_byte_identical(self):
        mx = minimax_prompt()
        ds = deepseek_prompt()
        self.assertEqual(len(mx), len(ds),
                         '两引擎提示词长度应一致：MiniMax=%d / DeepSeek=%d'
                         % (len(mx), len(ds)))
        self.assertEqual(mx, ds, 'OCR 文字链的提示词必须逐字节相同，降级不得改口径')

    def test_identical_across_different_text(self):
        """换一份 OCR 文本仍要一致（防止靠某条样例"碰巧"相同）。"""
        other = 'OCR第1行：7P环保磅布三文治 0.9黑 1642.5y 45支\n'
        self.assertEqual(minimax_prompt(other), deepseek_prompt(other))


class OcrPromptUnionContentTests(unittest.TestCase):
    """性质 B：并集内容齐全（主干来自图片版，另并入自由文本版的通用约束）。"""

    def setUp(self):
        self.prompt = minimax_prompt()

    def test_contains_table_row_alignment_rules(self):
        """表格行对齐是 OCR 文字最核心的规则，不许丢。"""
        self.assertIn('【关键规则 — 表格行严格按「行号」列对齐', self.prompt)
        self.assertIn('相邻行同数字禁止互换', self.prompt)
        self.assertIn('双数字配对检查', self.prompt)

    def test_contains_literal_fidelity_rules(self):
        self.assertIn('【关键规则 — 字面保真', self.prompt)
        self.assertIn('【关键规则 — 备注提取】', self.prompt)
        self.assertIn('【关键规则 — 汇总行识别与跳过】', self.prompt)

    def test_contains_union_only_sections(self):
        """这两段原属自由文本版，并集后两条路径都要有。"""
        self.assertIn('【关键规则 — 严禁编造】', self.prompt)
        self.assertIn('【数据一致性参考约束', self.prompt)

    def test_contains_dynamic_injections(self):
        """候选清单与用户累积补充必须注入，否则 MiniMax 仍比 DeepSeek 少一截。"""
        self.assertIn('【候选产品清单 — 共 ', self.prompt)
        self.assertIn('OCR 识别的文字如下：', self.prompt)


class CandidateRuleCountTests(unittest.TestCase):
    """候选清单标题的「全文 N 件」必须来自实时 COUNT(*)（2026-12-10）。

    改前写死 1145，而 product 表已 2119 行 —— 模型会以为清单只覆盖全库 1%，
    削弱「清单仅作参考」的约束。本类锁住"不再写死"与"DB 不可用时优雅退化"。
    """

    def test_uses_live_count_from_db(self):
        from blueprints.ocr.engines.deepseek import _build_candidate_rule
        from blueprints.ocr.product_knowledge import _product_total_count
        total = _product_total_count()
        self.assertIsNotNone(total, '测试库应能读到 product 表')
        rule = _build_candidate_rule([('纯胶', '1.2黑软')])
        self.assertIn(f'全文 {total} 件', rule)
        self.assertNotIn('全文 1145 件', rule, '写死的旧数字不得回归')

    def test_omits_total_when_db_unavailable(self):
        from blueprints.ocr.engines.deepseek import _build_candidate_rule
        with patch('blueprints.ocr.engines.deepseek._product_total_count',
                   return_value=None):
            rule = _build_candidate_rule([('纯胶', '1.2黑软')])
        self.assertNotIn('全文', rule, 'DB 不可用时不该硬凑一个数字')
        self.assertIn('共 1 项】', rule)

    def test_empty_candidates_skips_db_lookup(self):
        """无候选时不查 DB（省一次查询，也保证返回空串）。"""
        from blueprints.ocr.engines.deepseek import _build_candidate_rule
        with patch('blueprints.ocr.engines.deepseek._product_total_count') as m:
            self.assertEqual(_build_candidate_rule([]), '')
        m.assert_not_called()


class OcrPromptDeliberateExclusionTests(unittest.TestCase):
    """性质 C：自由文本专属的三段故意不并入 —— 它们教模型"按空格拆品名"，
    与【表格行严格按「行号」列对齐】直接打架。日后有人"补全并集"时本类会红。
    """

    def test_excludes_free_text_input_shapes(self):
        prompt = minimax_prompt()
        self.assertNotIn('【常见输入形态(参考)】', prompt)

    def test_excludes_free_text_quantity_rules(self):
        prompt = minimax_prompt()
        self.assertNotIn('【数量 + 单位 + 备注的解析规则】', prompt)

    def test_excludes_free_text_name_split_rules(self):
        prompt = minimax_prompt()
        self.assertNotIn('【品名/规格拆分规则】', prompt)

    def test_excludes_separator_splitting_clause(self):
        prompt = minimax_prompt()
        self.assertNotIn('按分隔符逐个提取', prompt,
                         '「按换行/斜杠/空格分隔逐个提取」与表格列对齐冲突，已剔除')


class FreeTextPathRegressionTests(unittest.TestCase):
    """性质 D：入库页「粘贴文本」入口（ocr_mode=False）行为不变。"""

    def setUp(self):
        self.prompt = deepseek_prompt(OCR_SAMPLE, ocr_mode=False)

    def test_still_uses_free_text_prompt(self):
        self.assertIn('【常见输入形态(参考)】', self.prompt)
        self.assertIn('【品名/规格拆分规则】', self.prompt)
        self.assertIn('【数量 + 单位 + 备注的解析规则】', self.prompt)

    def test_does_not_leak_ocr_rules(self):
        self.assertNotIn('【关键规则 — 表格行严格按「行号」列对齐', self.prompt)
        self.assertNotIn('OCR 识别的文字如下：', self.prompt)

    def test_uses_free_text_footer(self):
        self.assertIn('用户输入的文本如下：', self.prompt)


class PaddleMiniMaxWiringTests(unittest.TestCase):
    """降级调用必须显式带 ocr_mode=True，否则静默退回自由文本提示词。"""

    def test_fallback_passes_ocr_mode(self):
        from blueprints.ocr.engines.paddle_minimax import PaddleOCRMiniMaxEngine
        eng = PaddleOCRMiniMaxEngine.__new__(PaddleOCRMiniMaxEngine)
        eng._minimax = MagicMock()
        eng._minimax.API_KEY = 'sk-real'
        eng._minimax.recognize_text.return_value = {'success': False, 'error': '截断'}
        eng._deepseek = MagicMock()
        eng._deepseek._ocr_image.return_value = OCR_SAMPLE
        eng._deepseek.recognize_text.return_value = {'success': True, 'items': []}

        eng.recognize(b'PNG', 'a.png')

        eng._deepseek.recognize_text.assert_called_once_with(OCR_SAMPLE, ocr_mode=True)


if __name__ == '__main__':
    unittest.main()
