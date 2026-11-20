# -*- coding: utf-8 -*-
"""杂胶续页 24 行「加入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_zajiao2.py；清单见 tools/_zajiao2_data.py。
本次不删除任何行、不改分类表、不改 schema。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table（演练会复现）。
"""
import datetime
import os
import re
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _zajiao2_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                           ROWS, BASELINE_TOTAL, EXPECTED_TOTAL)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
NAME = '杂胶'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构/算术断言 ---------------------------------------------
print('=== 24-row checklist (image rows 37..60) ===')
print('%3s | %-6s | %-12s | %-14s | %-3s | %-4s | %-10s | %s'
      % ('no', 'code', 'spec', 'model', 'base', 'aux', 'stock', 'aux_qty'))
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-12s | %-14s | %-3s | %-4s | %-10s | %s' % (
        no, code, spec, model, base, aux,
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))
    print('      bytes: spec=%s' % ' '.join(hex(ord(c)) for c in spec))

codes = [r[1] for r in ROWS]
assert codes == ['%06d' % n for n in range(20135, 20159)], 'ABORT: code sequence'
assert len(set(codes)) == 24, 'ABORT: duplicate codes'
assert all(r[2] == NAME and r[5] == '码' and r[6] == '1码' for r in ROWS), 'ABORT: constant columns'
# 行 56-60 规格半角空格 + 38.5y 型号
for r in ROWS[-5:]:
    assert r[3] == ('%.1f黑 特硬' % (0.6 + 0.2 * (r[0] - 56))), 'ABORT: teying spec %r' % r[3]
    assert r[4] == '38.5y', 'ABORT: teying model %r' % r[4]
    assert r[3].count(' ') == 1 and '\u3000' not in r[3], 'ABORT: space not half-width'
non_null = 0
for r in ROWS:
    stock, auxq = r[7], r[8]
    if stock is None:
        assert auxq is None, 'ABORT: partial NULL row %d' % r[0]
        continue
    m = re.match(r'^(\d+(?:\.\d+)?)码$', auxq or '')
    assert m and abs(float(m.group(1)) - float(stock)) < 1e-9, 'ABORT: arithmetic row %d' % r[0]
    non_null += 1
assert non_null == 17, 'ABORT: non-null count %d' % non_null
print('STRUCTURE + ARITHMETIC PASS (17 valued rows, 7 double-NULL rows)')

# ---- 2. WAL 在线备份 ------------------------------------------------------
if os.path.exists(BAK):
    fail('backup target already exists: %s' % BAK)
src = sqlite3.connect(DB, timeout=30)
src.execute('PRAGMA busy_timeout = 30000')
dst = sqlite3.connect(BAK)
src.backup(dst)
dst.close()
src.close()
print('BACKUP =', BAK, '| size =', os.path.getsize(BAK))
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
BASE = {
    'total_p': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat26': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL or BASE['cat26'] != 36:
    fail('backup baseline unexpected: %r' % (BASE,))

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
    return (code, NAME, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)


mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat26': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat26'] = 60
if reh != expect:
    fail('rehearsal state unexpected: got %r expect %r' % (reh, expect))
mem.close()
print('REHEARSAL PASSED')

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
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 3, 3):
        fail('category node 26 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != 36:
        fail('live baseline drifted (total=%d cat26=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 24 or n_cat != 60 or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat26=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat26 36 -> 60' % (before, after))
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
print('=== POST-INSERT VERIFY ===')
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
    for field, want in (('product_name', NAME), ('specification', spec),
                        ('model', model), ('base_unit', base), ('aux_unit', aux),
                        ('aux_quantity', auxq), ('category_id', CATEGORY_ID), ('status', 1)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    if stock is None:
        if g['stock_quantity'] is not None:
            mismatches.append((code, 'stock_quantity', g['stock_quantity'], None))
    elif g['stock_quantity'] is None or abs(g['stock_quantity'] - stock) > 1e-6:
        mismatches.append((code, 'stock_quantity', g['stock_quantity'], stock))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('all NULL columns (barcode/cost_price/conversion_rate/preset_price) =',
      all(all(x[f] is None for f in ('barcode', 'cost_price', 'conversion_rate', 'preset_price'))
          for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_id range =', min(x['product_id'] for x in got), '..',
      max(x['product_id'] for x in got))
print('--- read-back ---')
for x in got:
    print(' ', x['product_id'], x['product_code'], repr(x['specification']),
          'model=', repr(x['model']), x['base_unit'], x['aux_unit'],
          x['stock_quantity'], repr(x['aux_quantity']), x['created_at'])
print('r41 spec bytes =', [hex(ord(c)) for c in by_code['020139']['specification']])
print('r56 spec bytes =', [hex(ord(c)) for c in by_code['020154']['specification']])
print('r56 model bytes =', [hex(ord(c)) for c in by_code['020154']['model']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
