# -*- coding: utf-8 -*-
"""Append the 2026-11-14 SOP index into workspace memory + daily log.

Keeps each file's original line ending (MEMORY.md = CRLF, daily log = LF).
Every replacement asserts a unique hit so a silent partial edit cannot pass.
"""
import io
import os

ROOT = r'D:/WORKLOG-APP'
MEM = os.path.join(ROOT, '.workbuddy', 'memory', 'MEMORY.md')
LOG = os.path.join(ROOT, '.workbuddy', 'memory', '2026-11-14.md')


def load(path):
    with open(path, 'rb') as f:
        raw = f.read()
    nl = '\r\n' if b'\r\n' in raw else '\n'
    return raw.decode('utf-8').replace('\r\n', '\n'), nl


def save(path, text, nl):
    payload = text.replace('\n', nl).encode('utf-8')
    with open(path, 'wb') as f:
        f.write(payload)
    return payload


MEM_RULES_OLD = "5. Moonshot kimi-k2.6 锁死 `temperature=1`（改温度会 400）"
MEM_RULES_NEW = MEM_RULES_OLD + "\n" + (
    "6. 批量维护 `product` 等主数据表走四步：**WAL 在线备份 → 备份内存副本演练 → "
    "显式清单+断言事务写入 → 独立进程复核**，缺一不可；口径分歧（编号位数 / 字段来源 / "
    "空值语义）先让用户拍板。完整 SOP 见 `CLAUDE.md` 末尾「商品档案批量维护 SOP」，"
    "脚本骨架见 `tools/_delete_cat141_products.py` / `_insert_cat141_from_image.py`"
)

MEM_PIT_OLD = "- 入库页**无 `/re-ocr`、无 copy-paper 上传端点**（出货独占 re-ocr；出货+装柜有 copy-paper）。"
MEM_PIT_NEW = MEM_PIT_OLD + "\n" + (
    "- **`product` 表悬空 FK（2026-11-14）**：`weight_category_id` 的 `REFERENCES` 指向已被 "
    "DROP 的 `product_weight_categories`（`models/_init.py:1084`）→ FK=ON 下**任何 product "
    "INSERT/DELETE 都报 `no such table: main.product_weight_categories`**，页面新增/删除商品目前是坏的。"
    "未修（修需重建表）；绕过用一次性维护连接 `PRAGMA foreign_keys=OFF` + 前置断言该列全 NULL / 子表无引用。"
    "外部 sqlite 工具默认 FK=OFF，手工删不触发 CASCADE。\n"
    "- **外部台账 ≠ 库内数据**：源表 9 位 `0206004xx` vs 库内 8 位 `020604xx`、库存数值不同、`****` 脱敏；"
    "「条数对不上」先查多出的行在**删前**是否存在（按编号 / 名称+规格 / 其它分类三路），别当漏删。\n"
    "- **截图/Excel 识读防错**：分块 3x 放大成硬编码清单，再找数据内在算术关系做断言"
    "（商品类 `库存 = 支数 × 每支码数 + 散码`，由 `aux_unit` / `aux_quantity` 解析）—— 能排除行错位；"
    "写入后逐字段读回比对。字段映射别把「辅助单位」当成条码列。\n"
    "- **明细表增删列**：表头/服务端行/JS 建行三处同步 → 全库 grep `tds[n]`/`nth-child` 索引整体偏移 → "
    "共享弹窗按表头 `th.product-code-col` 自适应（别写死列数）→ AI 比对列逗号选择器会插错位置 → "
    "锁定旧实现的测试重写 + jsdom 验证各页 td 数。新行 `created_at` 走库 DDL 的 UTC "
    "`CURRENT_TIMESTAMP`，与 `models/_init.py` 的 `localtime` 不一致，别擅自改。"
)

LOG_ANCHOR = (
    "  - 三页历史单据里含 RA 的行按 `(name,spec)` 精确匹配新商品的命中率：出货 82/93、入库 78/108、"
    "装柜 5/5；未命中的是历史规格写法与档案不一致（既有文本快照口径问题），不是本次插入引入。"
)
LOG_APPEND = """

## 经验与流程沉淀（本轮 4 件事 → 可复用 SOP）

- 已把「外部台账 → `product` 批量维护」与「明细表增删列」两套流程写进 `CLAUDE.md` 末尾新章节
  **「商品档案批量维护 SOP（2026-11-14 沉淀 · 可复用）」**：A 动手前口径对齐 / B 六步流程
  （只读定位→影响面预检→WAL 备份→内存演练→断言事务写入→独立复核）/ C 三个硬约束
  （悬空 FK、外部工具 FK=OFF、时间戳 UTC）/ D 截图识读防错（算术自检）/ E 加列 checklist /
  F 四个可复用脚本骨架。
- `.workbuddy/memory/MEMORY.md`：硬规则新增第 6 条、易忘的坑补 4 条**索引**（细节不重复，指向 CLAUDE.md）。
- 下次同类任务入口：先读 `CLAUDE.md` 该节 → 抄 `tools/_delete_cat141_products.py` /
  `_insert_cat141_from_image.py` / `_patch_inbound_code_column.py` / `_verify_inbound_code_column.js`。
- 落盘方式（沿用项目约定）：CLAUDE.md 用「末尾追加 + 唯一命中」避免 2026-10-09 跨段替换丢内容事故；
  MEMORY.md 二进制读写保 CRLF、日志保 LF；改后跑 `tools/audit_claude_md_section_f.py` + grep 核对落点。
"""


def apply(path, pairs, append_text=None):
    text, nl = load(path)
    before_lines = text.count('\n')
    for old, new in pairs:
        n = text.count(old)
        if n != 1:
            raise SystemExit('ABORT: %s -> anchor hit %d times (want 1): %r'
                             % (os.path.basename(path), n, old[:60]))
        text = text.replace(old, new, 1)
        print('  replaced 1 anchor:', old[:44])
    if append_text:
        text = text.rstrip('\n') + '\n\n' + append_text.lstrip('\n')
    raw = save(path, text, nl)
    crlf = raw.count(b'\r\n')
    total_lf = raw.count(b'\n')
    # For CRLF files: any bare LF is a mismatch. For LF files: any CRLF is a mismatch.
    mismatch = (total_lf - crlf) if nl == '\r\n' else crlf
    print('  %-24s lines %d -> %d | nl=%s | line-ending mismatches=%d (want 0)'
          % (os.path.basename(path), before_lines, text.count('\n'),
             repr(nl), mismatch))


print('=== MEMORY.md ===')
apply(MEM, [(MEM_RULES_OLD, MEM_RULES_NEW), (MEM_PIT_OLD, MEM_PIT_NEW)])
print('=== 2026-11-14.md ===')
apply(LOG, [], LOG_APPEND)
print('DONE')
