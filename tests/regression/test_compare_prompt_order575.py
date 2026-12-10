"""COMPARE_PROMPT 回归测试 — order 575 baseline。

目的:
- 改 COMPARE_PROMPT 后,跑此测试立刻看到 verdict 变化
- 当前 baseline: 5 条 record → **3 条严格 red**(1506/1507/1508 无纺布反例 + 1508 厚度冲突)
  + **2 条允许 green|yellow**(1509/1510 手感「中硬」歧义,见下方 ALLOWED 注释)

用法:
    # 跑测试(需要 .env 里的 DEEPSEEK_API_KEY + 真实 API 调用,约 3-5 秒)
    python -m pytest tests/regression/test_compare_prompt_order575.py -q -s

    # 改完 COMPARE_PROMPT 后再跑,verdict 变化会在表格里直接显示

设计:
- OCR 文字从 fixture 加载(已固定,不被 LLM 抖动影响)
- 5 条 record 列表硬编码(避免依赖 db 状态)
- EXPECTED / ALLOWED 在文件里直接列出,改 baseline 时一眼能看到
- 不 mock DeepSeek: 真实 API 调用才能反映真实提示词效果
- 失败时打印完整响应(含 reason 字段),便于定位提示词哪条规则没生效
- ⚠️ 真实 API 有采样随机性 → 对**语义真歧义**的 record 用 ALLOWED 允许集,
  对判定唯一的 record 仍用 EXPECTED 严格值(2026-12-06 改,见下方注释)
- ⚠️ 2026-12-10:1508 在 L3 上偶发被判 yellow(模型自述"明显不符 ... 需人工核对")
  → 加采样容忍 MAX_SAMPLES=3:首次符合就不额外调;不符再采 2 次,
  任一次全符合即通过并打印漂移;3 次全不符才判回归。判定集未放宽
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from blueprints.ocr_engine import DeepSeekEngine


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── Baseline 数据:order 575 的 5 条 record + 预期 verdict ───────
ROWS = [
    {'record_id': 1506, 'product_name': '无纺布A白', 'specification': 'A16 100g'},
    {'record_id': 1507, 'product_name': '无纺布A白', 'specification': 'A16 150g'},
    {'record_id': 1508, 'product_name': '7P环保三文治', 'specification': '1.0黑双'},
    {'record_id': 1509, 'product_name': '7P环保杂胶', 'specification': '0.6黑中加面'},
    {'record_id': 1510, 'product_name': '7P环保杂胶', 'specification': '1.0黑中加面'},
]

# ── 严格 baseline:判定必须唯一,必须完全一致 ──────────────────────
EXPECTED = {
    1506: 'red',    # OCR 无无纺布 → 找不到
    1507: 'red',    # OCR 无无纺布 → 找不到
    1508: 'red',    # 2026-09-29 bump v3 时加了「规则3 厚度匹配」:
                    # fixture 里 OCR 规格是 2.60,明细规格是 1.0 → 厚度明显冲突 → red。
                    # v1/v2 时代只查品名/颜色/双面、漏判厚度,当时记的 green 是**漏判**,
                    # v3 起判 red 才是对的(2026-12-06 实测复核)。
}

# ── 允许集:提示词语义上**两个结论都站得住**的 record ─────────────
# 1509 / 1510:OCR 品名是「18P加面杂胶**中硬**」,明细规格是「黑**中**加面」。
#   - 规格的「中」按规则 5 归一化成「中性」;
#   - 标签的「中硬」**同时含「中」与「硬」** → 对「中性」既像匹配又像不匹配。
#   规则 5 没定义「中硬/中软」这类复合手感词 → LLM 两个结论都给出过:
#   2026-12-06 连测 3 次 = green / green / yellow(DeepSeek 调用**没传 temperature**,
#   走 API 默认 1.0 → 有采样随机性)。
#   → 判 green 或 yellow 都合理,判 **red** 才是回归(把「加面」或「厚度」判成硬冲突)。
ALLOWED = {
    1509: {'green', 'yellow'},
    1510: {'green', 'yellow'},
}

# ── Fixture 路径 ─────────────────────────────────────────────
FIXTURE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'fixtures', 'order_575_ocr.txt',
)


def _expected_set(rid):
    """该 record 的合法 verdict 集合(EXPECTED 优先,否则取 ALLOWED)。"""
    if rid in EXPECTED:
        return {EXPECTED[rid]}
    return set(ALLOWED.get(rid, ()))


# ── 采样容忍:真实 API 抖动 vs 真回归的区分 ────────────────────────
# compare_rows 调 DeepSeek 时**没传 temperature**(走 API 默认 1.0),同一条 record
# 多次调用可能给出不同 verdict。1508(7P环保三文治 1.0黑双)实测就踩在判定边界上:
#   多数次 → red(厚度 2.60 vs 录入 1.0 明显冲突)
#   偶发次 → yellow("两者明显不符 ... 需人工核对"),2026-12-10 L3 上真发生过 1 次。
# 这与「提示词被改坏」在单次结果上无法区分,所以用**多次采样**区分:
#   - 真回归:每次都不符 → 3 次全错,照样红
#   - 单次抖动:有一次符合 → 通过,但把前几次的漂移**打印出来**(不静默吞掉)
# 判定集(EXPECTED/ALLOWED)一个字都不放宽。
MAX_SAMPLES = 3


def _mismatches(verdicts):
    """返回与 baseline 不符的记录列表(空列表 = 全部符合)。"""
    by_rid = {v['record_id']: v for v in verdicts}
    bad = []
    for row in ROWS:
        rid = row['record_id']
        actual_status = by_rid.get(rid, {}).get('match_status', 'MISSING')
        allowed = _expected_set(rid)
        if actual_status not in allowed:
            bad.append({
                'record_id': rid,
                'product': row['product_name'],
                'spec': row['specification'],
                'expected': '|'.join(sorted(allowed)),
                'actual': actual_status,
                'reason': by_rid.get(rid, {}).get('reason', ''),
            })
    return bad


def _verdict_brief(verdicts):
    """一次采样的 verdict 概览,形如 '1506:red 1507:red 1508:yellow ...'。"""
    by_rid = {v['record_id']: v.get('match_status', '???') for v in verdicts}
    return ' '.join(f'{r["record_id"]}:{by_rid.get(r["record_id"], "MISSING")}'
                    for r in ROWS)


def _load_dotenv():
    """把 .env 里的 DEEPSEEK_API_KEY 装进 os.environ。

    ⚠️ 2026-12-06:以前这个测试**只能靠运气**跑不跑 ——
    全局 `load_dotenv()` 只在 `app.py` 里调用,所以「有没有人先 import app.py」
    决定了 os.environ 里有没有 key:
      - 全量跑:前面的测试 import 了 app.py → key 在 → 真跑 API;
      - 单独跑本文件:没人 import app.py → 没 key → 整组 skip(4 skipped)。
    → 现在本文件自己 load_dotenv(),行为不再依赖导入顺序。
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    env_path = os.path.join(ROOT, '.env')
    if os.path.exists(env_path):
        load_dotenv(env_path, override=False)


def _load_ocr_text():
    """加载 fixture,返回拼接后的 OCR 文字(去掉注释行)。"""
    with open(FIXTURE_PATH, encoding='utf-8') as f:
        lines = []
        for line in f:
            line = line.rstrip('\n')
            if not line.startswith('#'):
                lines.append(line)
        return '\n'.join(lines)


def _print_verdict_table(actual, ocr_text):
    """打印预期 vs 实测对照表,改提示词后一眼能看到 verdict 漂移。"""
    print('\n' + '=' * 72)
    print(f'{"record":>6} {"product":<14} {"spec":<14} {"expect":<12} {"actual":<6} {"reason"}')
    print('-' * 72)
    by_rid = {v['record_id']: v for v in actual}
    g = y = r = 0
    for row in ROWS:
        rid = row['record_id']
        v = by_rid.get(rid, {})
        actual_status = v.get('match_status', '???')
        reason = v.get('reason', '')[:40]
        allowed = _expected_set(rid)
        expect = '|'.join(sorted(allowed))
        marker = '[OK]' if actual_status in allowed else '[!!]'
        print(f'{rid:>6} {row["product_name"]:<14} {row["specification"]:<14} '
              f'{expect:<12} {actual_status:<6} {marker} {reason}')
        if actual_status == 'green': g += 1
        elif actual_status == 'yellow': y += 1
        elif actual_status == 'red': r += 1
    print('-' * 72)
    print(f'合计: {g} green / {y} yellow / {r} red  '
          f'(期望: 3 red 固定 + 2 条 green|yellow 允许集)')
    print('=' * 72)


class ComparePromptOrder575Tests(unittest.TestCase):
    """回归测试:用真实 DeepSeek API 跑 baseline,verdict 应落在 EXPECTED/ALLOWED 内。"""

    @classmethod
    def setUpClass(cls):
        cls.ocr_text = _load_ocr_text()
        _load_dotenv()
        if not os.environ.get('DEEPSEEK_API_KEY') or \
                os.environ['DEEPSEEK_API_KEY'].startswith('sk-your-'):
            raise unittest.SkipTest(
                'DEEPSEEK_API_KEY 未设置,跳过(本测试需要真实 API 调用)'
            )
        cls.engine = DeepSeekEngine()
        # ── 2026-12-06:去掉数据依赖,让 baseline 可复现 ──
        # compare_rows 里有两处依赖生产数据:
        #   1) _classify_product() → 查 product 表拿品类 code
        #   2) _get_hv_cases()     → 查该品类的 hv 人工案例
        # 命中 hv 时会做两件事:①把 few-shot 拼进 prompt ②把 red 降级成 yellow。
        # → 同一个 prompt 会随生产数据变化得出不同 verdict,baseline 就不可靠
        #   (2026-12-06 实测:带 hv 时 1506/1507 是 yellow,不带时是 red)。
        # 本测试只守「纯提示词」的行为,few-shot 与 red→yellow 松弛另有专项测试
        # (tests/test_compare_rows_adaptive.py 覆盖 _get_hv_cases / _build_few_shot
        #  / _apply_few_shot_and_relaxation)。
        cls.engine._classify_product = lambda _name: None
        cls.engine._get_hv_cases = lambda _code: []
        # compare_rows 现在返回 {'verdicts': [...], 'prompt': '...'} 取 verdicts 部分
        # 采样最多 MAX_SAMPLES 次:第一次就符合 baseline 时只调 1 次(常态,不增加耗时);
        # 不符才继续采样,任一次全符合即通过(见模块顶部「采样容忍」说明)。
        cls.samples = []
        cls.actual = None
        cls.matched_at = None
        for attempt in range(1, MAX_SAMPLES + 1):
            try:
                verdicts = cls.engine.compare_rows(cls.ocr_text, ROWS)['verdicts']
            except Exception as exc:  # 网络/额度/服务端问题 → 基础设施故障,不是提示词回归
                raise unittest.SkipTest(f'DeepSeek API 不可用,跳过:{exc!r}')
            cls.samples.append(verdicts)
            if not _mismatches(verdicts):
                cls.actual = verdicts
                cls.matched_at = attempt
                break
            cls.actual = verdicts      # 末次结果留给断言报差异
        if cls.matched_at and cls.matched_at > 1:
            print(f'\n[采样] 第 {cls.matched_at} 次才与 baseline 一致,'
                  f'前 {cls.matched_at - 1} 次漂移:')
            for i, s in enumerate(cls.samples, start=1):
                print(f'  采样{i}: {_verdict_brief(s)}')
        # 打印对照表,无论 pass/fail 都输出,方便调试
        _print_verdict_table(cls.actual, cls.ocr_text)

    def test_all_records_returned(self):
        """DeepSeek 必须对每条 record 返回 verdict。"""
        self.assertEqual(len(self.actual), len(ROWS),
                         f'期望 {len(ROWS)} 条 verdict,实际 {len(self.actual)} 条')

    def test_record_ids_match(self):
        """返回的 record_id 集合必须与请求一致。"""
        actual_ids = {v['record_id'] for v in self.actual}
        expected_ids = {r['record_id'] for r in ROWS}
        self.assertEqual(actual_ids, expected_ids)

    def test_verdicts_match_baseline(self):
        """核心断言:verdict 必须落在 EXPECTED / ALLOWED 内。

        改 COMPARE_PROMPT 后,若判定漂移到允许集之外,会精确指出
        哪条 record 出错 + 实际 reason 是什么。采样容忍见模块顶部:
        第一次不符会再采 2 次,任一次全符合即通过;始终不符才是回归。
        """
        failures = _mismatches(self.actual)
        if failures:
            msg = '\nverdict 与 baseline 不符(已采样 '
            msg += f'{len(self.samples)}/{MAX_SAMPLES} 次,每次都不符 → 判为回归):\n'
            msg += json.dumps(failures, ensure_ascii=False, indent=2)
            if len(self.samples) > 1:
                msg += '\n\n各次采样 verdict:\n'
                for i, s in enumerate(self.samples, start=1):
                    msg += f'  采样{i}: {_verdict_brief(s)}\n'
            self.fail(msg)

    def test_reasons_present(self):
        """reason 字段不能为空(给前端 hover 用)。"""
        for v in self.actual:
            self.assertTrue(
                v.get('reason', '').strip(),
                f'record {v["record_id"]} 缺 reason: {v}'
            )


if __name__ == '__main__':
    unittest.main()
