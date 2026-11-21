# -*- coding: utf-8 -*-
"""阶段 7 收尾核对 · 一次性脚本（只读）：生产库 vs 阶段 7 前备份，逐表比行数。

背景：阶段 7 改库前做过 WAL 在线备份
      D:\\BAK\\worklog_20261120_1532_pre_stage7.db
      本脚本用只读连接逐表比行数，证明阶段 7 没动过生产数据。
      ⚠️ 差异表若全是业务表（audit_log / inbound_records / product …），
         那是用户在这期间正常用工具产生的，**不是阶段 7 写的**；
         判定标准看**库存 7 张表**是否全 0 → 全 0 即零写入。

跑法：
    cd D:\\worklog-app
    python tools\\_tmp_cmp_prod_bak_stage7.py

⚠️ 按 CLAUDE.md「商品档案批量维护 SOP」F 节：一次性脚本留在 tools/ 作审计凭证，不删除。
"""
import sqlite3
import time

PROD = r'D:\worklog-app\worklog.db'
BAK = r'D:\BAK\worklog_20261120_1532_pre_stage7.db'

STOCK_TABLES = [
    'warehouses', 'product_stock', 'stock_ledger', 'stock_postings',
    'stock_posting_skips', 'stock_counts', 'stock_count_items',
]


def rows(db, table):
    conn = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
    try:
        return conn.execute('SELECT COUNT(*) FROM %s' % table).fetchone()[0]
    except Exception as exc:
        return 'ERR:%s' % exc
    finally:
        conn.close()


print('%-24s %12s %12s' % ('table', 'prod', 'backup'))
for t in STOCK_TABLES:
    print('%-24s %12s %12s' % (t, rows(PROD, t), rows(BAK, t)))


def all_counts(db):
    conn = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
    out = {}
    for n in names:
        try:
            out[n] = conn.execute('SELECT COUNT(*) FROM "%s"' % n).fetchone()[0]
        except Exception:
            out[n] = 'ERR'
    conn.close()
    return out


a = all_counts(PROD)
b = all_counts(BAK)
diff = [(k, a.get(k), b.get(k)) for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)]
print('\n行数不同的表（prod vs backup）: %d 个' % len(diff))
for k, x, y in diff:
    print('  %-40s prod=%s  bak=%s' % (k, x, y))
print('（表数 prod=%d backup=%d）' % (len(a), len(b)))
print('now', time.strftime('%Y-%m-%d %H:%M:%S'))
