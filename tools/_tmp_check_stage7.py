# -*- coding: utf-8 -*-
"""临时:核对阶段 7 浏览器实测后的库内状态。"""
import sqlite3
import sys

db = sys.argv[1] if len(sys.argv) > 1 else r'D:\worklog-app\worklog_stage7_tmp.db'
c = sqlite3.connect(db)
c.row_factory = sqlite3.Row
try:
    print('=== product_stock ===')
    for r in c.execute('SELECT warehouse_id, product_id, quantity, is_tracking '
                       'FROM product_stock ORDER BY product_id'):
        print('  ', dict(r))

    print('=== stock_ledger ===')
    for r in c.execute('SELECT id, biz_type, uniq_key, product_id, quantity, memo, '
                       'occurred_at, balance_after, operator_id '
                       'FROM stock_ledger ORDER BY id'):
        print('  ', dict(r))

    print('=== audit_log(库存相关,最近 5 条) ===')
    for r in c.execute("SELECT id, action, entity_type, entity_id, user_id, detail "
                       "FROM audit_log WHERE action LIKE 'stock%' "
                       "ORDER BY id DESC LIMIT 5"):
        d = dict(r)
        print('  ', {k: d[k] for k in ('id', 'action', 'entity_type',
                                       'entity_id', 'user_id')})
        print('     detail=', (d['detail'] or '')[:260])

    print('=== A1 余额 vs 流水 ===')
    for r in c.execute(
            'SELECT ps.warehouse_id, ps.product_id, ps.quantity, '
            'COALESCE((SELECT SUM(sl.quantity) FROM stock_ledger sl '
            '  WHERE sl.warehouse_id = ps.warehouse_id '
            '  AND sl.product_id = ps.product_id), 0) AS s '
            'FROM product_stock ps'):
        d = dict(r)
        ok = abs(float(d['quantity']) - float(d['s'])) < 1e-6
        print(f"   wh={d['warehouse_id']} pid={d['product_id']} "
              f"qty={d['quantity']} sum_ledger={d['s']} {'OK' if ok else '❌差异'}")
finally:
    c.close()
