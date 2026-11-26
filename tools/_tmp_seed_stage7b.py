# -*- coding: utf-8 -*-
"""临时:阶段 7 实测 —— 给「已停用」的 pid=1 再记一笔入库(内部累计 0 → 40)。

⭐ 目的:验证 A8 —— 停用期间内部累计会继续长,
   重新启用(走盘点)后余额必须 = **实盘数**,而不是内部累计 40。
"""
import os
import sqlite3
import sys
import uuid
from datetime import datetime

DB = os.environ.get('WORKLOG_DB') or r'D:\worklog-app\worklog_stage7_tmp.db'
PID = 1
QTY = 40

conn = sqlite3.connect(DB, timeout=30)
conn.row_factory = sqlite3.Row
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _qty_compat import guard_legacy_seed
guard_legacy_seed(conn, __file__)
try:
    conn.execute('PRAGMA foreign_keys = OFF')
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    row = conn.execute(
        'SELECT quantity FROM product_stock WHERE warehouse_id = 1 AND product_id = ?',
        (PID,)).fetchone()
    cur = float(row['quantity']) if row else 0.0
    balance_after = cur + QTY
    conn.execute(
        'INSERT INTO stock_ledger (warehouse_id, biz_type, uniq_key, order_pk, record_id, '
        'product_id, quantity, unit, raw_quantity, raw_unit, factor, is_reversal, '
        'posting_id, operator_id, memo, occurred_at, balance_after, created_at) '
        "VALUES (1, 'inbound', ?, 0, 0, ?, ?, '张', ?, '张', 1, 0, NULL, NULL, ?, ?, ?, ?)",
        (f'stage7:inbound:{PID}:{uuid.uuid4().hex[:6]}', PID, float(QTY),
         float(QTY), '阶段7实测·停用期间入库', ts[:10], float(balance_after), ts))
    conn.execute(
        'UPDATE product_stock SET quantity = ?, '
        "updated_at = datetime('now','localtime') "
        'WHERE warehouse_id = 1 AND product_id = ?', (float(balance_after), PID))
    conn.commit()
    print(f'pid={PID} 内部累计 {cur} → {balance_after}(仍 is_tracking=0,对外显示 0)')
finally:
    conn.close()
