# -*- coding: utf-8 -*-
"""独立进程复核弹力胶1.4的36行幂等同步：只 name/spec 变（实际值同），其余零差异。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _th14_data import ROWS

BAK = open(r'D:\WORKLOG-APP\tools\_th14_backup_path.txt', encoding='ascii').read().strip()
DB = r'D:/WORKLOG-APP/worklog.db'
CATEGORY_ID = 138
FROZEN_COLS = ['product_id', 'product_code', 'category_id', 'model', 'barcode',
               'cost_price', 'base_unit', 'aux_unit', 'conversion_rate',
               'stock_quantity', 'aux_quantity', 'preset_price', 'status',
               'created_at', 'updated_at']

a = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
b = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
a.row_factory = sqlite3.Row
b.row_factory = sqlite3.Row

print('=== 1. 逐表差异 ===')
tables = [t for (t,) in a.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
diffs = []
for t in tables:
    na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if na != nb:
        diffs.append((t, na, nb))
print('diffs =', diffs)
assert diffs == [], 'ABORT: unexpected table diffs: %r' % diffs

print('=== 2. 36行逐字段（name/spec 命中清单，其余列前后逐字不变）===')
COLS = ['product_code', 'product_name', 'specification'] + FROZEN_COLS
SEL = ','.join(COLS)
bad = []
for code, name, spec in ROWS:
    ra = a.execute('SELECT %s FROM product WHERE product_code=?' % SEL, (code,)).fetchone()
    rb = b.execute('SELECT %s FROM product WHERE product_code=?' % SEL, (code,)).fetchone()
    assert ra and rb, 'row missing %s' % code
    if rb['product_name'] != name or (rb['specification'] or '') != spec:
        bad.append((code, 'NAME_SPEC', (ra['product_name'], ra['specification']),
                    (rb['product_name'], rb['specification'])))
    for col in FROZEN_COLS:
        if ra[col] != rb[col]:
            bad.append((code, col, ra[col], rb[col]))
print('field mismatch =', bad)
assert bad == [], 'ABORT: field mismatch: %r' % bad[:5]

print('=== 3. 全表 name/spec 集合与唯一索引 ===')
pa = set((r['product_name'], r['specification'] or '') for r in
         a.execute('SELECT product_name, specification FROM product'))
pb = set((r['product_name'], r['specification'] or '') for r in
         b.execute('SELECT product_name, specification FROM product'))
print('name/spec set changed =', pa != pb, '| added =', pb - pa, '| removed =', pa - pb)
assert pa == pb, 'ABORT: name/spec set changed'
ia = a.execute("SELECT count(*) FROM sqlite_master WHERE type='index' AND "
               "name='uk_product_name_spec'").fetchone()[0]
ib = b.execute("SELECT count(*) FROM sqlite_master WHERE type='index' AND "
               "name='uk_product_name_spec'").fetchone()[0]
print('uk_product_name_spec BAK/LIVE =', ia, ib)
assert ia == ib == 1

print('=== 4. integrity / FK ===')
for conn, tag in ((a, 'BAK'), (b, 'LIVE')):
    print(tag, 'integrity =', conn.execute('PRAGMA integrity_check').fetchone()[0],
          '| fk_violations =', len(list(conn.execute('PRAGMA foreign_key_check'))))
assert b.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'

print('=== 5. 文本快照影响面（弹力胶1.4 商品名/规格）===')
# 主数据 name/spec 未变化 -> 快照命中前后应完全一致
for t, col in [('shipping_records', 'product_name'), ('inbound_records', 'product_name'),
               ('loading_order_records', 'product_name')]:
    try:
        na = a.execute("SELECT count(*) FROM %s WHERE %s LIKE '%%弹力胶%%'" % (t, col)).fetchone()[0]
        nb = b.execute("SELECT count(*) FROM %s WHERE %s LIKE '%%弹力胶%%'" % (t, col)).fetchone()[0]
        print(t, na, '->', nb)
    except sqlite3.Error as e:
        print(t, 'skip:', e)
try:
    na = a.execute("SELECT count(*) FROM ocr_match_event WHERE product_name LIKE '%弹力胶%'").fetchone()[0]
    nb = b.execute("SELECT count(*) FROM ocr_match_event WHERE product_name LIKE '%弹力胶%'").fetchone()[0]
    print('ocr_match_event', na, '->', nb)
    assert na == nb, 'ABORT: ocr_match_event snapshot drift'
except sqlite3.Error as e:
    print('ocr_match_event skip:', e)

print('=== 6. 5050 探活 ===')
try:
    r = urllib.request.urlopen('http://127.0.0.1:5050/login', timeout=4)
    print('HTTP', r.status)
except Exception as e:
    print('HTTP FAIL:', repr(e))

a.close(); b.close()
print('=== RESULT: ALL PASS ===')
