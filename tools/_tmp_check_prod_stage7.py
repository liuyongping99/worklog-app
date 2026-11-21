# -*- coding: utf-8 -*-
"""阶段 7 收尾核对 · 一次性脚本（只读）：生产库是否被阶段 7 写入过。

背景：阶段 7（归零 + 启用/停用）全程在 5051 副本实例 + 临时库上跑，
      理论上生产库 worklog.db 零写入。本脚本用只读连接复核。

跑法：
    cd D:\\worklog-app
    python tools\\_tmp_check_prod_stage7.py

⚠️ 按 CLAUDE.md「商品档案批量维护 SOP」F 节：一次性脚本留在 tools/ 作审计凭证，不删除。
"""
import os
import sqlite3
import time

DB = r'D:\worklog-app\worklog.db'

print('prod db size', os.path.getsize(DB))
print('mtime', time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(os.path.getmtime(DB))))

conn = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
cur = conn.cursor()
queries = [
    ("audit_log stock_* 条数", "SELECT COUNT(*) FROM audit_log WHERE action LIKE 'stock_%'"),
    ("audit_log stock_zero", "SELECT COUNT(*) FROM audit_log WHERE action = 'stock_zero'"),
    ("audit_log stock_disable", "SELECT COUNT(*) FROM audit_log WHERE action = 'stock_disable'"),
    ("stock_ledger 行数", "SELECT COUNT(*) FROM stock_ledger"),
    ("stock_counts 行数", "SELECT COUNT(*) FROM stock_counts"),
    ("stock_count_items 行数", "SELECT COUNT(*) FROM stock_count_items"),
    ("product_stock 行数", "SELECT COUNT(*) FROM product_stock"),
    ("product_stock 已启用", "SELECT COUNT(*) FROM product_stock WHERE is_tracking = 1"),
    ("stock_postings 行数", "SELECT COUNT(*) FROM stock_postings"),
]
for label, q in queries:
    try:
        print('%-24s %s' % (label, cur.execute(q).fetchone()[0]))
    except Exception as exc:
        print('%-24s ERROR %s' % (label, exc))
conn.close()
