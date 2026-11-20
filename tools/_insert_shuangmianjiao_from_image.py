# -*- coding: utf-8 -*-
"""双面胶 36 行「插入」：WAL 备份 -> 内存副本演练 -> 断言事务插入 -> 逐字段读回。

严格只读预检见 tools/_precheck_shuangmianjiao.py；清单见 tools/_shuangmianjiao_data.py。
本次不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table（演练会复现）。

⚠️ 已识别但不擅自处理的口径分歧：装柜历史单据 4 行「高粘双面胶」规格写成
   '3mmBO'/'4mmBO'/'6mmBO'/'10mmBO'（字母 O = 0x4f），而本截图规格是
   '3mmB0'（数字 0 = 0x30，与编号 031101 首位逐像素 dice=1.0）。
   按「源头与 DB 口径一致、下游不靠换算弥补」照图写数字 0，
   不补别名、不改历史单据；插入后这 4 行仍不会回填，属既存 OCR 误差。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _shuangmianjiao_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                                  ROWS, BASELINE_TOTAL, EXPECTED_TOTAL)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 36-row checklist (image rows 1..36, category 双面胶=47) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-10s | %-8s | %-22s | %-2s | %-12s | NULL | NULL' % (
        no, code, name, spec, model, base, aux))

codes = [r[1] for r in ROWS]
assert codes == ['0311%02d' % i for i in range(1, 37)], 'ABORT: code sequence (031101..031136)'
assert len(set(codes)) == 36, 'ABORT: duplicate codes'
assert all(r[1].startswith('0311') for r in ROWS), 'ABORT: prefix must be 0311'
assert all(r[2] in ('双面胶', '高粘双面胶') and r[5] in ('件', '卷') for r in ROWS), \
    'ABORT: name/base_unit'
assert all(r[3] and r[4] and r[6] for r in ROWS), 'ABORT: spec/model/aux must be non-empty'
assert all(r[7] is None and r[8] is None for r in ROWS), 'ABORT: all 36 rows must be double NULL'
assert all('\uff08' not in r[4] for r in ROWS[:32]), 'ABORT: rows 1-32 pure ASCII model'
assert all(r[4].endswith('（央士）') for r in ROWS[32:]), 'ABORT: rows 33-36 fullwidth tail'
assert ROWS[3][6] == '1件=6条' and ROWS[14][6] == '1件=756卷', 'ABORT: special aux_unit'
assert ROWS[34][4] == '6mm*24m*528r（央士）', 'ABORT: row35 24m'
assert ROWS[0][3] == '3mmB0' and ROWS[0][4] == '2.7mm*18y*480r', 'ABORT: row1 cells'
assert sum(1 for r in ROWS if r[5] == '件') == 13, 'ABORT: 件 count 13'
assert sum(1 for r in ROWS if r[5] == '卷') == 23, 'ABORT: 卷 count 23'
assert sum(1 for r in ROWS if r[2] == '高粘双面胶') == 4, 'ABORT: high-tack count 4'
for r in ROWS:
    for s in (r[2], r[3], r[4], r[6]):
        assert '\u3000' not in s, 'ABORT: full-width space in row %d' % r[0]
print('STRUCTURE PASS (36 rows, all double-NULL stock; no arithmetic check applicable)')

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
    'cat47': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL or BASE['cat47'] != 0:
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
    'cat47': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat47'] = 36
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
        fail('category node 47 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != 0:
        fail('live baseline drifted (total=%d cat47=%d), refusing to write' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 36 or n_cat != 36 or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat47=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat47 0 -> 36' % (before, after))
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
print('all 36 rows: 6 NULL columns verified =',
      all(all(x[f] is None for f in ('stock_quantity', 'aux_quantity', 'barcode',
                                     'cost_price', 'conversion_rate', 'preset_price'))
          for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_id range =', min(x['product_id'] for x in got), '..',
      max(x['product_id'] for x in got))
print('--- read-back (first 3 + last 4) ---')
for x in list(got)[:3] + list(got)[-4:]:
    print(' ', x['product_id'], x['product_code'], repr(x['product_name']),
          repr(x['specification']), repr(x['model']), x['base_unit'],
          repr(x['aux_unit']), x['created_at'])
print('r01 spec bytes =', [hex(ord(c)) for c in by_code['031101']['specification']])
print('r33 model bytes =', [hex(ord(c)) for c in by_code['031133']['model']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
