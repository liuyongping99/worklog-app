# -*- coding: utf-8 -*-
"""衣车油 3 行「加入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_yicheyou.py；清单见 tools/_yicheyou_data.py。
本次不删除任何行、不改分类表、不改 schema、不动 product_units。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table（演练会复现）。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _yicheyou_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                            ROWS, BASELINE_TOTAL, EXPECTED_TOTAL)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构/算术断言 ---------------------------------------------
print('=== 3-row checklist (image rows 1..3, category 衣车油=45) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-6s | %-6s | %-6s | %-2s | %-8s | %-6s | %s' % (
        no, code, name, spec, model, base, aux,
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))
    print('      bytes: spec=%s model=%s' % (
        ' '.join(hex(ord(c)) for c in spec),
        ' '.join(hex(ord(c)) for c in model)))

codes = [r[1] for r in ROWS]
assert codes == ['030801', '030802', '030803'], 'ABORT: code sequence (must be 0308)'
assert len(set(codes)) == 3, 'ABORT: duplicate codes'
assert all(r[1].startswith('0308') for r in ROWS), 'ABORT: prefix must be 0308'
assert all(r[2] == '衣车油' and r[5] == '桶' and r[6] == '1桶' for r in ROWS), \
    'ABORT: constant columns'
assert ROWS[0][3] == '6kg' and ROWS[0][4] == '6kg' and ROWS[0][7] == 14 \
       and ROWS[0][8] == '14桶', 'ABORT: row1 cells'
assert ROWS[1][3] == '170kg' and ROWS[1][4] == '170kg' \
       and ROWS[1][7] is None and ROWS[1][8] is None, 'ABORT: row2 cells'
assert ROWS[2][3] == '20kg' and ROWS[2][4] == '20kg' \
       and ROWS[2][7] is None and ROWS[2][8] is None, 'ABORT: row3 cells'
for r in ROWS:
    assert r[3] == r[4] and r[4].endswith('kg'), 'ABORT: spec/model shape row %d' % r[0]
    for s in (r[2], r[3], r[4], r[6]):
        assert '\u3000' not in s, 'ABORT: full-width space in row %d' % r[0]

non_null = 0
for r in ROWS:
    stock, auxq = r[7], r[8]
    if stock is None:
        assert auxq is None, 'ABORT: partial NULL row %d' % r[0]
        continue
    non_null += 1
    assert int(auxq.replace('桶', '')) == stock, 'ABORT: 桶数 != 库存 row %d' % r[0]
assert non_null == 1, 'ABORT: non-null count %d' % non_null
print('STRUCTURE + ARITHMETIC PASS (1 valued row: 14桶->14; 2 double-NULL rows)')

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
    'cat45': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL or BASE['cat45'] != 0:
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
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)


mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat45': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat45'] = 3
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
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 4, 3):
        fail('category node 45 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != 0:
        fail('live baseline drifted (total=%d cat45=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 3 or n_cat != 3 or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat45=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat45 0 -> 3' % (before, after))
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
    for field, want in (('product_name', name), ('specification', spec),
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
    print(' ', x['product_id'], x['product_code'], repr(x['product_name']),
          repr(x['specification']), 'model=', repr(x['model']),
          x['base_unit'], repr(x['aux_unit']), x['stock_quantity'],
          repr(x['aux_quantity']), x['created_at'])
print('r01 spec bytes =', [hex(ord(c)) for c in by_code['030801']['specification']])
print('r01 model bytes =', [hex(ord(c)) for c in by_code['030801']['model']])
print('r02 spec bytes =', [hex(ord(c)) for c in by_code['030802']['specification']])
print('r03 spec bytes =', [hex(ord(c)) for c in by_code['030803']['specification']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
