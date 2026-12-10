# -*- coding: utf-8 -*-
"""OCR 提示词共享规则片段的回归锁（2026-12-10）。

背景：
    MoonshotEngine 读**图片**、DeepSeekEngine 读**OCR 文字**，两个提示词整体不能合并，
    但其中的业务规则（单位归一 / 汇总行识别 / 码基计量）必须逐字一致 —— 否则同一张单
    换个引擎就得出不同结果。这些片段已提成模块级常量，本文件锁三件事：

    1. `_build_yard_rule()` 输出与重构前的字面量**逐字节相同**（md5 级）；
    2. 两个共享常量确实被两条提示词引用（防止下次改提示词时又内联回去）；
    3. MiniMaxEngine 必须继续**复用** DeepSeekEngine.STRUCT_PROMPT，不许复制成第二份。
"""
import hashlib
import unittest

from blueprints.ocr_engine import (
    PROMPT_HR,
    PROMPT_RULE_SKIP_SUMMARY_ROWS,
    PROMPT_RULE_UNIT_ALIAS,
    DeepSeekEngine,
    MiniMaxEngine,
    MoonshotEngine,
    _build_yard_rule,
)

# 重构前 yard_rule 的字面量（原样抄录，作为字节级基准，不要"顺手优化"文案）
EXPECTED_YARD_RULE = (
    '\n════════════════════════════════════════\n'
    '【关键规则 — 码基产品字段对齐(必须遵守)】\n'
    '════════════════════════════════════════\n'
    '以下产品按码(y)计量,字段必须这样填:\n'
    '  quantity = 码数(若文本里同时出现码数和支数,码数进 quantity)\n'
    '  unit = "y"\n'
    '  remark = 支数(形如"45支")\n'
    '即:若文本同时出现"45支"和码数(如 1642.5),码数进 quantity、unit 填 y、"45支"进 remark。\n'
    '码基产品清单: 无纺布、PVC桌布\n\n'
)


class SharedPromptRuleTests(unittest.TestCase):
    """共享常量与提示词的单一来源契约。"""

    def test_yard_rule_is_byte_identical_to_original_literal(self):
        """码基规则块必须与重构前逐字节相同（含全角标点、半角逗号、空格）。"""
        actual = _build_yard_rule(['无纺布', 'PVC桌布'])
        self.assertEqual(
            hashlib.md5(actual.encode('utf-8')).hexdigest(),
            hashlib.md5(EXPECTED_YARD_RULE.encode('utf-8')).hexdigest(),
        )
        self.assertEqual(actual, EXPECTED_YARD_RULE)

    def test_yard_rule_empty_when_no_names(self):
        """无码基产品时返回空串，调用方据此不注入（保持原 `if yard_names` 语义）。"""
        self.assertEqual(_build_yard_rule([]), '')
        self.assertEqual(_build_yard_rule(None), '')

    def test_unit_alias_shared_by_both_prompt_styles(self):
        """单位归一的两条规则必须同时出现在图片模式与文字模式提示词里。"""
        self.assertIn(PROMPT_RULE_UNIT_ALIAS, MoonshotEngine.PROMPT)
        self.assertIn(PROMPT_RULE_UNIT_ALIAS, DeepSeekEngine.STRUCT_PROMPT)

    def test_summary_row_rule_shared_by_both_prompt_styles(self):
        """汇总行识别的标题+说明+特征1 必须同时出现在两条提示词里。"""
        self.assertIn(PROMPT_RULE_SKIP_SUMMARY_ROWS, MoonshotEngine.PROMPT)
        self.assertIn(PROMPT_RULE_SKIP_SUMMARY_ROWS, DeepSeekEngine.STRUCT_PROMPT)

    def test_divergent_clauses_stay_divergent(self):
        """特征2 两引擎**故意不同**（DeepSeek 是加强版）—— 断言差异仍在。

        这条看着像"测错误行为"，其实是在防呆：若有人为了"统一"把特征2 也合并成
        共享常量，DeepSeek 会丢掉"OCR 文字最后 1~2 行"的定位提示，属于行为回退。
        真要合并必须先跑真实截图回归，届时再改本测试。
        """
        self.assertIn('出现在表格末尾（所有商品行之后）', MoonshotEngine.PROMPT)
        self.assertIn('出现在所有商品行之后（OCR 文字的最后 1~2 行）', DeepSeekEngine.STRUCT_PROMPT)
        self.assertIn('特征5', DeepSeekEngine.STRUCT_PROMPT)
        self.assertNotIn('特征5', MoonshotEngine.PROMPT)

    def test_minimax_reuses_deepseek_prompt_object(self):
        """MiniMax 必须复用 DeepSeek 提示词**对象本身**，不允许复制成第二份文本。"""
        self.assertIs(MiniMaxEngine.STRUCT_PROMPT, DeepSeekEngine.STRUCT_PROMPT)

    def test_prompt_hr_is_the_separator_line(self):
        """分隔线常量本身不得缩水或换字符（全角等号的条数会影响模型分段识别）。"""
        self.assertEqual(PROMPT_HR, '════════════════════════════════════════\n')
        self.assertEqual(PROMPT_RULE_SKIP_SUMMARY_ROWS.count(PROMPT_HR), 2)


if __name__ == '__main__':
    unittest.main()
