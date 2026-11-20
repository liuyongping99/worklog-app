# -*- coding: utf-8 -*-
"""特殊用途胶 4 行「插入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_teshuyongjiao.py；清单见 tools/_teshuyongjiao_data.py。
本次不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table（演练会复现）。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _teshuyongjiao_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                                 ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                                 BASELINE_CAT, EXPECTED_CAT,
                                 EXPECTED_CODES, EXPECTED_SPECS, EXPECTED_MODELS,
                                 EXPECTED_NAMES, EXPECTED_BASES, EXPECTED_AUXS,
                                 EXPECTED_STOCKS, EXPECTED_AUXQS)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_teshuyongjiao_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 4-row checklist (category 特殊用途胶=52) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-10s | %-11s | %-18s | %-3s | %-4s | %-4s | %-5s' % (
        no, code, name, spec, model or 'NULL', base or 'NULL', aux or 'NULL',
        'NULL' if stock is None else stock, auxq or 'NULL'))

codes = [r[1] for r in ROWS]
assert len(ROWS) == 4 and codes == EXPECTED_CODES, 'ABORT: code list / order'
assert sorted(codes) == ['031901', '031902', '031903', '031904'], 'ABORT: code set'
assert len(set(codes)) == 4, 'ABORT: duplicate codes'
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS), 'ABORT: prefix must be 0319'
assert [r[2] for r in ROWS] == EXPECTED_NAMES, 'ABORT: names'
assert [r[3] for r in ROWS] == EXPECTED_SPECS, 'ABORT: specs'
assert [r[4] for r in ROWS] == EXPECTED_MODELS, 'ABORT: models'
assert [r[5] for r in ROWS] == EXPECTED_BASES, 'ABORT: base_units'
assert [r[6] for r in ROWS] == EXPECTED_AUXS, 'ABORT: aux_units'
assert [r[7] for r in ROWS] == EXPECTED_STOCKS, 'ABORT: stocks'
assert [r[8] for r in ROWS] == EXPECTED_AUXQS, 'ABORT: aux_qtys'
assert ROWS[0][7] == 2 and isinstance(ROWS[0][7], int), 'ABORT: row1 stock int 2'
assert ROWS[0][7] == int(ROWS[0][8][0]), 'ABORT: arithmetic self-check'
for r in ROWS:
    for s in (r[2], r[3], r[4], r[5], r[6], r[8]):
        if s is not None:
            assert '\u3000' not in s and ' ' not in s, 'ABORT: space in row %d' % r[0]
print('STRUCTURE PASS (4 rows; codes in screenshot order 031901/031902/031904/031903)')
print('  NOTE: row1 stock 2, aux 1桶, auxqty 2桶; 2*1=2 ✓')
print('  NOTE: row4 base_unit/aux_unit both NULL (blank in screenshot)')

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
    'cat52': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat52'] != BASELINE_CAT):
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
    'cat52': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat52'] = EXPECTED_CAT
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
        fail('category node 52 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat52=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 4 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat52=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat52 %d -> %d'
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
print('row1 model NULL =', by_code['031901']['model'] is None)
print('row4 base+aux NULL =', by_code['031903']['base_unit'] is None
      and by_code['031903']['aux_unit'] is None)
print('row2/3/4 stock+auxqty NULL =', all(by_code[c]['stock_quantity'] is None
                                         and by_code[c]['aux_quantity'] is None
                                         for c in ('031902', '031903', '031904')))
print('row1 stock typeof =', v.execute("SELECT typeof(stock_quantity) FROM product "
                                      "WHERE product_code='031901'").fetchone()[0])
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('unique codes =', v.execute('SELECT COUNT(*), COUNT(DISTINCT product_code) '
                                  'FROM product').fetchone()[:])
print('new product_ids =', [x['product_id'] for x in got])
for x in got:
    print(' ', tuple(x))
print('row1 spec bytes =', [hex(ord(c)) for c in by_code['031901']['specification']])
print('row2 spec bytes =', [hex(ord(c)) for c in by_code['031902']['specification']])
print('row4 model bytes =', [hex(ord(c)) for c in by_code['031903']['model']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
