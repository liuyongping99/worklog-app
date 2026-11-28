# -*- coding: utf-8 -*-
"""只读诊断：出货页面「从今天起待过账 N 单」到底由哪一单触发。

2026-11-27。不写库、不改数据。
"""
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

DB = r'D:\WORKLOG-APP\worklog.db'
FROM = '2026-11-24'

conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
conn.row_factory = sqlite3.Row

print('=== 1. stock_posting_skips 表结构 ===')
row = conn.execute(
    "SELECT sql FROM sqlite_master WHERE name='stock_posting_skips'").fetchone()
print(row['sql'] if row else '(表不存在)')

print('\n=== 2. 全部未解决 skipped 行 ===')
cols = [r['name'] for r in conn.execute('PRAGMA table_info(stock_posting_skips)')]
print('列:', cols)
skips = conn.execute(
    'SELECT * FROM stock_posting_skips WHERE resolved = 0 ORDER BY order_pk, record_id'
).fetchall()
print('未解决行数:', len(skips))
for s in skips:
    print(' ', dict(s))

print('\n=== 3. 生效日后创建的出货单 ===')
orders = conn.execute(
    "SELECT id, date, created_at, is_locked, customer, warehouse_id "
    "FROM shipping_orders WHERE substr(created_at,1,10) >= ? "
    "ORDER BY created_at DESC", (FROM,)).fetchall()
print('单数:', len(orders))

print('\n=== 4. 逐单复算 needs_posting 口径 ===')
bad = []
for o in orders:
    oid = o['id']
    total = conn.execute(
        'SELECT COUNT(*) FROM shipping_records WHERE order_pk = ?', (oid,)).fetchone()[0]
    posted = conn.execute(
        "SELECT COUNT(DISTINCT record_id) FROM stock_ledger "
        "WHERE biz_type='outbound' AND is_reversal=0 AND order_pk = ?", (oid,)).fetchone()[0]
    skip_all = conn.execute(
        'SELECT COUNT(*) FROM stock_posting_skips '
        'WHERE resolved=0 AND order_pk = ?', (oid,)).fetchone()[0]
    posted_ids = {r[0] for r in conn.execute(
        "SELECT record_id FROM stock_ledger WHERE biz_type='outbound' "
        "AND is_reversal=0 AND order_pk = ?", (oid,))}
    skip_ids = {r[0] for r in conn.execute(
        'SELECT record_id FROM stock_posting_skips '
        'WHERE resolved=0 AND order_pk = ?', (oid,))} - posted_ids
    skipped = len(skip_ids)
    pending = max(0, total - posted - skipped)
    complete = (posted > 0 and pending == 0 and skipped == 0)
    flag = '' if complete else '  <<< 待过账'
    if not complete:
        bad.append(oid)
    print(f"  id={oid} date={o['date']} created={o['created_at']} locked={o['is_locked']} "
          f"customer={o['customer']!r} total={total} posted={posted} "
          f"skipped={skipped}(原表{skip_all}) pending={pending} complete={complete}{flag}")
    if not complete:
        recs = conn.execute(
            'SELECT id, product_name, specification, quantity, unit '
            'FROM shipping_records WHERE order_pk = ? ORDER BY sort_order, id', (oid,)).fetchall()
        for r in recs:
            rid = r['id']
            has_led = rid in posted_ids
            has_skip = rid in skip_ids
            print(f"     明细 id={rid} 入账={has_led} 跳过={has_skip} "
                  f"{r['product_name']!r}/{r['specification']!r} qty={r['quantity']!r} {r['unit']!r}")

print('\n=== 5. 与页面函数 get_stock_status_bulk 对账 ===')
try:
    sys.path.insert(0, r'D:\WORKLOG-APP')
    from blueprints.stock_posting import get_stock_status_bulk, SPEC_OUTBOUND
    m = get_stock_status_bulk([o['id'] for o in orders], spec=SPEC_OUTBOUND)
    for oid, st in m.items():
        if st['needs_posting']:
            print('  函数判定 needs_posting=True ->', oid, st)
except Exception as e:
    print('  (导入失败)', type(e).__name__, e)

print('\n结论：触发红标的单 id =', bad)
conn.close()
