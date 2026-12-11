# -*- coding: utf-8 -*-
"""CLAUDE.md 关键落点完整性自检

两个起因:
  1. 2026-10-09 曾发生一次 Edit 覆盖导致 §f 项及配套段落静默丢失(用户先发现)
  2. 同日发现「技术栈 · AI 集成」只列 3 项、漏了 MiniMax / 复合引擎 / 百度语音

所以本脚本把「文档必须写全的关键事实」写成断言,改文档后跑一遍即可发现缺失。
分组:§f 导入即校验(15 项) + AI 集成清单完整性(11 项)。

新增断言时的坑:
  - 正则里别把 markdown 反引号位置写死 —— `**别按 `unit` 分流**` 这类嵌套反引号
    会让 `r'...`unit`...'` 匹配失败,改用宽松模式(r'别按 .*unit.* 分流')
  - a-f 序列检查能发现「某项被 Edit 吞掉」这类静默丢失
"""
import io
import os
import re
import sys

DOC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'CLAUDE.md')

with io.open(DOC, encoding='utf-8') as f:
    lines = f.readlines()
text = ''.join(lines)

# 2026-12-05：「关键实现细节」§3 的引擎对照表已迁到 docs/guide/关键实现细节.md，
# 5 条引擎断言改在合并文本上查（其它断言仍只查 CLAUDE.md，避免重复计数）。
IMPL_DOC = os.path.join(os.path.dirname(DOC), 'docs/guide/关键实现细节.md')
with io.open(IMPL_DOC, encoding='utf-8') as f:
    text_all = text + f.read()
ENGINE_ASSERTIONS = {
    '技术栈 moonshot 引擎', '技术栈 paddleocr 引擎', '技术栈 deepseek 引擎',
    '技术栈 minimax 引擎', '技术栈 复合引擎',
}

# (落点名, 判定:正则 or None=只查存在, 期望最少命中数)


def lit(s):
    """把普通字符串转成「字面量」正则 —— 用 re.escape 代替手写反斜杠转义。

    ⚠️ 2026-11-26 新增：原来 CHECKS 里手写 `r'...'` 时把 markdown 反引号和
    **表格对齐空格**写死了，正文只要改个排版（多个空格）断言就误报。
    实测一次误报把「16 处缺失」喊出来，其中 12 处其实内容都在。
    → **凡是查「某个词在不在」的断言，一律用 lit() + 宽松通配，别写死排版。**
    """
    return re.escape(s)

CHECKS = [
    # ── 概述 §a~§f 六个要点（2026-11-26：改宽松匹配，见下方「正则别写死」说明）──
    ('概述 §a 订单来源', lit('**a. 订单来源'), 1),
    ('概述 §b 两类图片', lit('**b. ') + '[^ ]*' + lit('每行两类图片'), 1),
    ('概述 §c 行级图 OCR 比对', lit('**c. ') + '[^ ]*' + lit('行级图 OCR'), 1),
    ('概述 §d 摆放图点数', lit('**d. ') + '[^ ]*' + lit('摆放图点数'), 1),
    ('概述 §e 免 AI 比对', lit('**e. ') + '[^ ]*' + lit('免 AI 比对标签图'), 1),
    ('概述 §f 导入即校验', lit('**f. ') + '[^ ]*' + lit('明细导入即校验'), 1),
    ('§12 子节「导入即校验」', lit('#### 导入即校验（概述 §f'), 1),
    ('§12 两轨对照表', lit('| **YPP（码基）**'), 1),
    ('§12 「别按 unit 分流」告警', r'别按 .*unit.* 分流', 1),
    ('§12 响应体字段表', lit('`mismatch_detail`') + '[ |]*dict', 1),
    ('§12 不落库拍板', lit('**不落库（2026-10-09 拍板）**'), 1),
    ('§12 前端消费', lit('`readImportFlags(rec)` —— **优先消费服务端字段**'), 1),
    ('§12 三个验证脚本', lit('tools/verify_import_validation_js.js'), 1),
    ('§20 口径同源声明', lit('与概述 §f / §12 的「导入即校验」**同一套判定口径**'), 1),
    ('待办已完成项', lit('概述 §f 的"导入即校验"闭环'), 1),

    # ── 技术栈「AI 集成」必须列全 5 引擎 + 百度语音 + 语音三档(2026-10-09 补)──
    # ⚠️ 2026-11-26：原来写死成 '`moonshot` | `MoonshotEngine`'（单空格），
    #    而 §3 的表格是**对齐排版**（中间多个空格）→ 4 个引擎断言全误报。
    #    改成 '[ |]*' 容忍空格与竖线。
    ('技术栈 moonshot 引擎', lit('`moonshot`') + '[ |]*' + lit('`MoonshotEngine`'), 1),
    ('技术栈 paddleocr 引擎', lit('`paddleocr`') + '[ |]*' + lit('`PaddleOCREngine`'), 1),
    ('技术栈 deepseek 引擎', lit('`deepseek`') + '[ |]*' + lit('`DeepSeekEngine`'), 1),
    ('技术栈 minimax 引擎', lit('`minimax`') + '[ |]*' + lit('`MiniMaxEngine`'), 1),
    ('技术栈 复合引擎', lit('`paddleocr_minimax`') + '[ |]*' + lit('`PaddleOCRMiniMaxEngine`'), 1),
    ('技术栈 百度语音', lit('**百度语音 API**'), 1),
    ('技术栈 语音三档管线', lit('语音录入三档降级管线'), 1),
    ('技术栈 百度不可用降级说明', lit('百度不可用自动降级 LLM'), 1),
    ('§3 百度勿漏清单告警', lit('别把百度语音漏出「AI 集成」清单'), 1),
    ('技术栈 依赖只 5 个的说明', lit('别被「五个引擎」误导成要装五个包'), 1),
    ('技术栈 引擎 key 对照表', lit('见「环境变量」表格'), 1),
]

fail = 0
print('=' * 74)
print('CLAUDE.md §f 落点完整性自检')
print('=' * 74)
for name, pat, least in CHECKS:
    hits = len(re.findall(pat, text_all if name in ENGINE_ASSERTIONS else text))
    ok = hits >= least
    if not ok:
        fail += 1
    print(f'  {"OK  " if ok else "MISS"} {name:30s} 命中 {hits} 次')

# 编码健康度:不该出现 HTML 实体
print('-' * 74)
ent = re.findall(r'&(?:amp|#x[0-9a-fA-F]+|lt|gt|quot);', text)
if ent:
    fail += 1
    uniq = sorted(set(ent))
    print(f'  FAIL 检出 HTML 实体残留 {len(ent)} 处: {uniq[:10]}')
    for i, ln in enumerate(lines, 1):
        if re.search(r'&(?:amp|#x[0-9a-fA-F]+|lt|gt|quot);', ln):
            print(f'       line {i}: {ln.strip()[:110]}')
else:
    print('  OK   无 HTML 实体残留')

# a-f 必须连续且有序
print('-' * 74)
letters = re.findall(r'^\s*- \*\*([a-f])\. ', text, re.M)
seq = ''.join(letters)
ok = seq == 'abcdef'
if not ok:
    fail += 1
print(f'  {"OK  " if ok else "FAIL"} a-f 序列连续有序  实际: {seq!r}')

print('=' * 74)
print(f'❌ {fail} 处缺失' if fail else f'✅ 全部 {len(CHECKS)} 个落点齐全，编码干净，a-f 有序')
sys.exit(1 if fail else 0)
