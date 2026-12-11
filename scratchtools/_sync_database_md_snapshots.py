# -*- coding: utf-8 -*-
"""按 2026-12-05 15:59 只读实测，同步 docs/guide/database.md 的行数快照。

（2026-12-11 起 CLAUDE.md 简表已下沉为「表名速查 + 链接」，本脚本不再写 CLAUDE.md。）
"""
import sqlite3
from pathlib import Path

ROOT = Path('D:/WORKLOG-APP')
con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)


def rows(t):
    return con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]


# 实测值（从只读连接取，不硬编码）
R = {t: rows(t) for t in (
    'shipping_images', 'placement_marks', 'product_stock', 'stock_ledger',
    'stock_postings', 'stock_counts', 'stock_count_items', 'audit_log',
    'ocr_match_event', 'daily_order_check')}
ss = con.execute(
    "SELECT source, COUNT(*) FROM shipping_images GROUP BY source").fetchall()
SRC = dict(ss)
print('实测行数:', R)
print('source:', SRC)

dbp = ROOT / 'docs/guide/database.md'
db = dbp.read_text(encoding='utf-8')

REPL_DB = [
    ('2026-12-05 14:35', '2026-12-05 15:59'),
    ('出货 1,404 订单 / 3,935 记录 / 9,359 图片',
     f'出货 1,404 订单 / 3,935 记录 / {R["shipping_images"]:,} 图片'),
    ('| 出货 | 5,249 | 3,024 | 1,002 | 84 |',
     f'| 出货 | {SRC["upload"]:,} | {SRC["placement"]:,} | {SRC["ai"]:,} | {SRC["copy_paper_label"]:,} |'),
    ('**行数**：9,359　**模型**：`ShippingImage`',
     f'**行数**：{R["shipping_images"]:,}　**模型**：`ShippingImage`'),
    ('| `placement_marks` | 出货摆放图点击标记 | 11,397 |',
     f'| `placement_marks` | 出货摆放图点击标记 | {R["placement_marks"]:,} |'),
    ('**行数**：570　**模型**：`ProductStock`',
     f'**行数**：{R["product_stock"]:,}　**模型**：`ProductStock`'),
    ('2,119 个 SKU 中仅 570 个有 `product_stock` 行',
     f'2,119 个 SKU 中仅 {R["product_stock"]:,} 个有 `product_stock` 行'),
    ('**行数**：796　**模型**：`StockLedger`',
     f'**行数**：{R["stock_ledger"]:,}　**模型**：`StockLedger`'),
    ('**行数**：90　**模型**：`StockPosting`',
     f'**行数**：{R["stock_postings"]:,}　**模型**：`StockPosting`'),
    ('**行数**：73　**模型**：`StockCount`',
     f'**行数**：{R["stock_counts"]:,}　**模型**：`StockCount`'),
    ('**行数**：161　**模型**：`StockCountItem`',
     f'**行数**：{R["stock_count_items"]:,}　**模型**：`StockCountItem`'),
    ('**行数**：23,092　**模型**：`AuditLog`',
     f'**行数**：{R["audit_log"]:,}　**模型**：`AuditLog`'),
    ('**行数**：5,274　**模型**：`OcrMatchEvent`',
     f'**行数**：{R["ocr_match_event"]:,}　**模型**：`OcrMatchEvent`'),
    ('| `daily_order_check` | 41 |',
     f'| `daily_order_check` | {R["daily_order_check"]} |'),
]

hits = 0
for old, new in REPL_DB:
    n = db.count(old)
    assert n == 1, f'docs/guide/database.md 期望 1 处命中，实际 {n}: {old[:55]}'
    db = db.replace(old, new, 1)
    hits += 1
dbp.write_text(db, encoding='utf-8', newline='')
print(f'docs/guide/database.md 替换 {hits} 处')

# CLAUDE.md 简表：2026-12-11 起已下沉（该节只留表名速查 + 链接，不再存行数）→
# 本脚本只维护 docs/guide/database.md，不再写 CLAUDE.md。
# 理由：行数会漂移，两边各存一份就得每次同步两处；下沉后单一数据源 = docs/guide/database.md。
# 若要恢复：先把 CLAUDE.md「### 表名速查」换回带行数的表，再从这里接回 OLD_DESC/OLD_NUM。
print('CLAUDE.md 简表已下沉（2026-12-11），本脚本只同步 docs/guide/database.md')

