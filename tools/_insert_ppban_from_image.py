# -*- coding: utf-8 -*-
"""PP板 30 行「加入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_ppban.py；清单见 tools/_ppban_data.py。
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
from _ppban_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                         ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                         SHARED_MODEL, NAME_PIAN, NAME_CHONG, NAME_PLAIN)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构/算术断言 ---------------------------------------------
print('=== 30-row checklist (image rows 1..30, category PP板=73) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-13s | %-13s | %-14s | %-2s | %-10s | %-9s | %s' % (
        no, code, name, spec, model or 'NULL', base, aux,
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))
    print('      bytes: name=%s | spec=%s' % (
        ' '.join(hex(ord(c)) for c in name),
        ' '.join(hex(ord(c)) for c in spec)))

codes = [r[1] for r in ROWS]
assert sorted(codes) == ['%06d' % n for n in range(60201, 60231)], 'ABORT: code range'
assert len(set(codes)) == 30, 'ABORT: duplicate codes'
assert all(r[2].startswith('PP板') and r[5] in ('kg', '张', '件') for r in ROWS), \
    'ABORT: constant columns'
assert [r[1] for r in ROWS[23:]] == ['060224', '060226', '060225', '060227',
                                     '060229', '060228', '060230'], 'ABORT: code disorder'
assert ROWS[17][4] == '1' and ROWS[17][3] == '1.0', 'ABORT: row18 spec/model'
assert ROWS[22][3] == '0.6环保片装', 'ABORT: row23 spec'
assert sum(1 for r in ROWS if r[4] is None) == 7, 'ABORT: NULL model count'
assert sum(1 for r in ROWS if r[4] == SHARED_MODEL) == 19, 'ABORT: shared model count'
assert sum(1 for r in ROWS if r[2] == NAME_PIAN) == 19
assert sum(1 for r in ROWS if r[2] == NAME_PLAIN) == 4
assert sum(1 for r in ROWS if r[2] == NAME_CHONG) == 7
for r in ROWS:
    for s in (r[2], r[3], r[4] or ''):
        assert '\u3000' not in s, 'ABORT: full-width space in row %d' % r[0]


def parse_zhang(auxqty):
    m = re.match(r'^(\d+(?:\.\d+)?)张$', auxqty)
    assert m, 'ABORT: 张 aux_qty format %r' % auxqty
    return float(m.group(1))


def parse_kg(auxqty):
    m = re.match(r'^(?:(\d+)支)?(?:(\d+(?:\.\d+)?)kg)?$', auxqty)
    assert m and (m.group(1) or m.group(2)), 'ABORT: kg aux_qty format %r' % auxqty
    return int(m.group(1) or 0) * 50 + float(m.group(2) or 0)


non_null = 0
for r in ROWS:
    stock, auxq, aux = r[7], r[8], r[6]
    if stock is None:
        assert auxq is None, 'ABORT: partial NULL row %d' % r[0]
        continue
    non_null += 1
    val = parse_zhang(auxq) if aux == '1张' else (
        parse_kg(auxq) if aux == '1支=50kg' else None)
    assert val is not None, 'ABORT: unexpected aux with value at row %d' % r[0]
    assert abs(val - float(stock)) < 1e-9, 'ABORT: arithmetic row %d' % r[0]
assert non_null == 18, 'ABORT: non-null count %d' % non_null
print('STRUCTURE + ARITHMETIC PASS (18 valued rows, 12 double-NULL rows)')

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
    'cat73': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL or BASE['cat73'] != 0:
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
    'cat73': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat73'] = 30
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
        fail('category node 73 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != 0:
        fail('live baseline drifted (total=%d cat73=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 30 or n_cat != 30 or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat73=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat73 0 -> 30' % (before, after))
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
print('r01 name bytes   =', [hex(ord(c)) for c in by_code['060201']['product_name']])
print('r24 name bytes   =', [hex(ord(c)) for c in by_code['060224']['product_name']])
print('r01 model bytes  =', [hex(ord(c)) for c in by_code['060201']['model']])
print('r18 model bytes  =', [hex(ord(c)) for c in by_code['060218']['model']])
print('r23 spec bytes   =', [hex(ord(c)) for c in by_code['060223']['specification']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
