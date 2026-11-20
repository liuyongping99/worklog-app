# -*- coding: utf-8 -*-
"""文具胶 2 行「插入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_wenjujiao.py；清单见 tools/_wenjujiao_data.py。
本次不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table（演练会复现）。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _wenjujiao_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                             ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                             BASELINE_CAT, EXPECTED_CAT)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_wenjujiao_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 2-row checklist (category 文具胶=49) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-8s | %-14s | %-16s | %-2s | %-16s | NULL | NULL' % (
        no, code, name, spec, model, base, aux))

codes = [r[1] for r in ROWS]
assert len(ROWS) == 2 and codes == ['031301', '031302'], 'ABORT: code list'
assert len(set(codes)) == 2, 'ABORT: duplicate codes'
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS), 'ABORT: prefix must be 0313'
assert all(r[2] == '文具胶' and r[5] == '条' for r in ROWS), 'ABORT: name/base_unit'
assert all(r[3] and r[4] and r[6] for r in ROWS), 'ABORT: spec/model/aux non-empty'
assert all(r[7] is None and r[8] is None for r in ROWS), 'ABORT: double NULL'
assert ROWS[0][3] == '12*480r' and ROWS[0][4] == '11*480r*38y', 'ABORT: row1 12 vs 11'
assert ROWS[1][3] == '18*320r*大码' and ROWS[1][4] == '18*320r*35m', 'ABORT: row2 cells'
assert ROWS[0][6] == '1件=48条=480卷' and ROWS[1][6] == '1件=40条=320卷', 'ABORT: aux units'
for r in ROWS:
    assert r[6][-2] == '0' and ord(r[6][-2]) == 0x30, 'ABORT: aux last digit must be ASCII 0'
    for s in (r[2], r[3], r[4], r[6]):
        assert '\u3000' not in s, 'ABORT: full-width space in row %d' % r[0]
print('STRUCTURE PASS (2 rows, all double-NULL stock; no arithmetic check applicable)')
print('  NOTE: row1 spec starts 12 while model starts 11 — kept verbatim by design')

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
with open(BAK_PTR, 'w', encoding='ascii') as f:
    f.write(BAK + '\n')
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
BASE = {
    'total_p': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat49': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat49'] != BASELINE_CAT):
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
    'cat49': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat49'] = EXPECTED_CAT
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
        fail('category node 49 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat49=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 2 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat49=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat49 %d -> %d'
          % (before, after, before_cat, n_cat))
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
                        ('category_id', CATEGORY_ID), ('status', 1)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    for field in ('stock_quantity', 'aux_quantity', 'barcode', 'cost_price',
                  'conversion_rate', 'preset_price'):
        if g[field] is not None:
            mismatches.append((code, field, g[field], None))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('6 NULL columns verified =',
      all(all(x[f] is None for f in ('stock_quantity', 'aux_quantity', 'barcode',
                                     'cost_price', 'conversion_rate', 'preset_price'))
          for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_ids =', [x['product_id'] for x in got])
for x in got:
    print(' ', tuple(x))
print('r1 spec bytes  =', [hex(ord(c)) for c in by_code['031301']['specification']])
print('r1 model bytes =', [hex(ord(c)) for c in by_code['031301']['model']])
print('r2 spec bytes  =', [hex(ord(c)) for c in by_code['031302']['specification']])
print('r2 model bytes =', [hex(ord(c)) for c in by_code['031302']['model']])
print('r1 aux bytes   =', [hex(ord(c)) for c in by_code['031301']['aux_unit']])
print('r2 aux bytes   =', [hex(ord(c)) for c in by_code['031302']['aux_unit']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
