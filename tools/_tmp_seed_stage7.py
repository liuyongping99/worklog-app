# -*- coding: utf-8 -*-
"""临时:给 5051 实例的临时库造一点库存数据(阶段 7 浏览器实测用)。

⚠️ 只作用于 WORKLOG_DB 指向的临时库,**不碰生产库**。
造数成对写:一条 opening 流水 + 一行 product_stock(A1 保证两者一致)。
"""
import os
import sqlite3
import sys
import uuid
from datetime import datetime

DB = os.environ.get('WORKLOG_DB') or r'D:\worklog-app\worklog_stage7_tmp.db'

conn = sqlite3.connect(DB, timeout=30)
conn.row_factory = sqlite3.Row
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _qty_compat import guard_legacy_seed
guard_legacy_seed(conn, __file__)
try:
    conn.execute('PRAGMA foreign_keys = OFF')
    rows = conn.execute(
        "SELECT product_id, product_code, product_name, specification, base_unit "
        "FROM product WHERE status = 1 ORDER BY product_id LIMIT 3").fetchall()
    if not rows:
        print('没有商品')
        raise SystemExit(1)

    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    day = ts[:10]
    for i, r in enumerate(rows):
        pid = int(r['product_id'])
        qty = [30, 20, 10][i]
        conn.execute(
            'INSERT INTO stock_ledger (warehouse_id, biz_type, uniq_key, order_pk, record_id, '
            'product_id, quantity, unit, raw_quantity, raw_unit, factor, is_reversal, '
            'posting_id, operator_id, memo, occurred_at, balance_after, created_at) '
            "VALUES (1, 'opening', ?, 0, 0, ?, ?, ?, ?, ?, 1, 0, NULL, NULL, ?, ?, ?, ?)",
            (f'stage7:seed:{pid}:{uuid.uuid4().hex[:6]}', pid, float(qty),
             r['base_unit'] or '码', float(qty), r['base_unit'] or '码',
             '阶段7实测·测试期初', day, float(qty), ts))
        conn.execute(
            'INSERT INTO product_stock (warehouse_id, product_id, quantity, is_tracking, '
            "tracking_started_at, updated_at) VALUES (1, ?, ?, 1, ?, "
            "datetime('now','localtime')) "
            'ON CONFLICT(warehouse_id, product_id) DO UPDATE SET '
            'quantity = excluded.quantity, is_tracking = 1',
            (pid, float(qty), ts))
        print(f"seed pid={pid} code={r['product_code']} name={r['product_name']} "
              f"spec={r['specification']!r} qty={qty}")
    conn.commit()
    print('OK')
finally:
    conn.close()
