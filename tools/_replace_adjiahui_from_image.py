# -*- coding: utf-8 -*-
"""A级大度灰板 18 行「清空后插入」：WAL 备份 -> 内存副本演练 -> 断言事务(DELETE+INSERT) -> 逐字段读回。

删前节点101 原 18 行（id 50..66 + 1232，编号 01010401..01010418），
按显式 product_id 清单 + category_id 双断言删除，再插入截图 18 行（编号 01010402..01010419）。
不改分类表、不改 schema、不动 product_units、不改历史单据。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 DELETE/INSERT 均报 no such table（演练复现）。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _adjiahui_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, ROWS,
                            BASELINE_TOTAL, EXPECTED_TOTAL, BASELINE_CAT, EXPECTED_CAT,
                            EXPECTED_OLD_IDS, EXPECTED_CODE_SET)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_adjiahui_backup_path.txt'

def fail(msg):
    raise SystemExit('ABORT: ' + msg)

# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 18-row checklist (category A级大度灰板=101, REPLACE) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-12s | %-20s | %-20s | %s/%s | %s' % (
        no, code, name, spec, model, base, aux,
        'NULL' if stock is None else '%s/%s' % (stock, auxq)))

codes = [r[1] for r in ROWS]
assert len(ROWS) == 18 and len(set(codes)) == 18 and sorted(codes) == EXPECTED_CODE_SET
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS)
assert '01010401' not in codes and '01010419' in codes
n_qty = sum(1 for r in ROWS if r[7] is not None)
assert n_qty == 8, 'ABORT: expected 8 rows with qty, got %d' % n_qty
print('STRUCTURE PASS (18 rows; 010104 prefix; 8 rows with qty; 10 rows NULL)')

# ---- 2. WAL 在线备份 ------------------------------------------------------
if os.path.exists(BAK):
    fail('backup target already exists: %s' % BAK)
if not os.path.isdir(r'D:/BAK'):
    fail('backup dir D:/BAK missing')
src = sqlite3.connect(DB, timeout=30)
src.execute('PRAGMA busy_timeout = 30000')
dst = sqlite3.connect(BAK)
src.backup(dst)
dst.close()
src.close()
print('BACKUP =', BAK, '| size =', os.path.getsize(BAK))
with open(BAK_PTR, 'w', encoding='ascii') as f:
    f.write(BAK + '\n')
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
BASE = {
    'total_p': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat101': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
OLD_IDS = sorted(x[0] for x in b.execute(
    'SELECT product_id FROM product WHERE category_id=?', (CATEGORY_ID,)))
b.close()
print('BACKUP BASE =', BASE)
print('OLD product_ids (node101) =', OLD_IDS)
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat101'] != BASELINE_CAT or OLD_IDS != sorted(EXPECTED_OLD_IDS)):
    fail('backup baseline unexpected (ids=%r): %r' % (OLD_IDS, BASE))

# ---- 3. 备份内存副本演练 --------------------------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.execute('PRAGMA foreign_keys = ON')
fk_on_err = ''
try:
    mem.execute('INSERT INTO product (product_code, product_name, category_id, status) '
                'VALUES (?,?,?,?)', ('_PROBE_', '_PROBE_', CATEGORY_ID, 1))
except sqlite3.Error as e:
    fk_on_err = str(e)
    mem.rollback()
print('REHEARSAL FK=ON error =', repr(fk_on_err))
if 'product_weight_categories' not in fk_on_err:
    fail('expected dangling-FK error did not appear; refusing to bypass FK blindly')

INSERT_SQL = ('INSERT INTO product '
              '(product_code, product_name, category_id, specification, model, '
              ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
              ' stock_quantity, aux_quantity, preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)')

def values(r):
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)

mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
deleted = cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id=?'
                      % ','.join('?' * len(OLD_IDS)), OLD_IDS + [CATEGORY_ID]).rowcount
assert deleted == 18, 'rehearsal delete count %d' % deleted
for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat101': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != BASE:
    fail('rehearsal state unexpected: got %r expect %r' % (reh, BASE))
mem.close()
print('REHEARSAL PASSED (delete 18 + insert 18, net zero)')

# ---- 4. 生产库单事务写入 --------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')
print('LIVE connection foreign_keys =', con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    node = cur.execute('SELECT id, category_name, category_code, parent_id, level '
                       'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 11, 4):
        fail('category node 101 changed: %r' % (node,))
    live_ids = sorted(x[0] for x in cur.execute(
        'SELECT product_id FROM product WHERE category_id=?', (CATEGORY_ID,)))
    if live_ids != OLD_IDS:
        fail('live node101 product_ids drifted: %r != %r' % (live_ids, OLD_IDS))
    live_codes = sorted(x[0] for x in cur.execute(
        'SELECT product_code FROM product WHERE category_id=?', (CATEGORY_ID,)))
    exp_old_codes = sorted('010104%02d' % i for i in range(1, 19))
    if live_codes != exp_old_codes:
        fail('live node101 codes drifted')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat101=%d)' % (before, before_cat))
    deleted = cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id=?'
                          % ','.join('?' * len(OLD_IDS)), OLD_IDS + [CATEGORY_ID]).rowcount
    if deleted != 18:
        con.rollback()
        fail('delete count %d != 18, rolled back' % deleted)
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 18 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat101=%d total=%d), rolled back'
             % (affected, n_cat, after))
    # 新编号集合断言
    new_codes = sorted(x[0] for x in cur.execute(
        'SELECT product_code FROM product WHERE category_id=?', (CATEGORY_ID,)))
    if new_codes != EXPECTED_CODE_SET:
        con.rollback()
        fail('post-write code set mismatch: %r' % new_codes)
    con.commit()
    print('DELETE =', deleted, '| INSERT affected =', affected,
          '| product %d -> %d | cat101 %d -> %d' % (before, after, before_cat, n_cat))
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()

# ---- 5. 逐字段读回 --------------------------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
got = v.execute('SELECT * FROM product WHERE product_code IN (%s) ORDER BY product_code'
                % ','.join('?' * len(codes)), codes).fetchall()
print('=== POST-REPLACE VERIFY ===')
print('product total =', v.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('new rows =', len(got))
by_code = {x['product_code']: x for x in got}
mismatches = []
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if code not in by_code:
        mismatches.append((code, 'MISSING', None, None))
        continue
    g = by_code[code]
    for field, want in (('product_name', name), ('specification', spec),
                        ('model', model), ('base_unit', base), ('aux_unit', aux),
                        ('stock_quantity', stock), ('aux_quantity', auxq),
                        ('category_id', CATEGORY_ID), ('status', 1)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    for field in ('barcode', 'cost_price', 'conversion_rate', 'preset_price'):
        if g[field] is not None:
            mismatches.append((code, field, g[field], None))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('4 always-NULL columns verified =',
      all(all(x[f] is None for f in ('barcode', 'cost_price',
                                     'conversion_rate', 'preset_price'))
          for x in got))
qty_rows = [(x['product_code'], x['stock_quantity'], x['aux_quantity'])
            for x in got if x['stock_quantity'] is not None or x['aux_quantity'] is not None]
print('rows with qty =', len(qty_rows), qty_rows)
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('unique codes =', v.execute('SELECT COUNT(*), COUNT(DISTINCT product_code) '
                                  'FROM product').fetchone()[:])
print('new product_ids =', [x['product_id'] for x in got])
print('OLD ids removed =', all(
    v.execute('SELECT COUNT(*) FROM product WHERE product_id=?', (i,)).fetchone()[0] == 0
    for i in OLD_IDS))
print('01010401 removed =', v.execute(
    "SELECT COUNT(*) FROM product WHERE product_code='01010401'").fetchone()[0] == 0)
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
