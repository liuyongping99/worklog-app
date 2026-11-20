# -*- coding: utf-8 -*-
"""PE板 25 行「加入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_peiban.py；清单见 tools/_peiban_data.py。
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
from _peiban_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                          ROWS, BASELINE_TOTAL, EXPECTED_TOTAL)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构/算术断言 ---------------------------------------------
print('=== 25-row checklist (image rows 1..25, category PE板=72) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-12s | %-14s | %-16s | %-2s | %-22s | %-9s | %s' % (
        no, code, name, spec, model, base, aux,
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))
    print('      bytes: name=%s | spec=%s' % (
        ' '.join(hex(ord(c)) for c in name),
        ' '.join(hex(ord(c)) for c in spec)))

codes = [r[1] for r in ROWS]
assert codes == ['%06d' % n for n in range(60101, 60126)], 'ABORT: code sequence'
assert len(set(codes)) == 25, 'ABORT: duplicate codes'
assert all(r[2].startswith('PE板') and r[5] in ('kg', '张') for r in ROWS), 'ABORT: constant columns'
assert ROWS[8][4] == '17y左右/支/50kg', 'ABORT: row9 model'
assert ROWS[11][6] == '1支=42.016807码=', 'ABORT: row12 truncated aux'
assert ROWS[23][4] == '110*91cm' and ROWS[23][5] == '张', 'ABORT: row24 special'
assert ROWS[24][3] == '1.2冲板 白色' and ROWS[24][4] == '1.2冲板', 'ABORT: row25 spec/model'
for r in ROWS:
    for s in (r[2], r[3]):
        assert '\u3000' not in s, 'ABORT: full-width space in row %d' % r[0]


def parse(auxqty):
    m = re.match(r'^(?:(\d+)支)?(\d+(?:\.\d+)?)kg$', auxqty)
    assert m, 'ABORT: aux_qty format %r' % auxqty
    return int(m.group(1) or 0), float(m.group(2))


non_null = 0
for r in ROWS:
    stock, auxq, aux = r[7], r[8], r[6]
    if stock is None:
        assert auxq is None, 'ABORT: partial NULL row %d' % r[0]
        continue
    non_null += 1
    if aux == '1支=50kg':
        pieces, loose = parse(auxq)
        assert abs(pieces * 50 + loose - float(stock)) < 1e-9, 'ABORT: arithmetic row %d' % r[0]
assert non_null == 10, 'ABORT: non-null count %d' % non_null
print('STRUCTURE + ARITHMETIC PASS (10 valued rows, 15 double-NULL rows, row12 special)')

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
    'cat72': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL or BASE['cat72'] != 0:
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
    'cat72': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat72'] = 25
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
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 7, 3):
        fail('category node 72 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != 0:
        fail('live baseline drifted (total=%d cat72=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 25 or n_cat != 25 or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat72=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat72 0 -> 25' % (before, after))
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
          x['base_unit'], x['aux_unit'], x['stock_quantity'],
          repr(x['aux_quantity']), x['created_at'])
print('r01 name bytes =', [hex(ord(c)) for c in by_code['060101']['product_name']])
print('r09 model bytes =', [hex(ord(c)) for c in by_code['060109']['model']])
print('r12 aux bytes =', [hex(ord(c)) for c in by_code['060112']['aux_unit']])
print('r24 model bytes =', [hex(ord(c)) for c in by_code['060124']['model']])
print('r25 spec bytes =', [hex(ord(c)) for c in by_code['060125']['specification']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
