# -*- coding: utf-8 -*-
"""卷装海绵329（加密）21 行「新增」：清单断言 -> WAL 备份 -> 内存副本演练
-> 单事务断言写入 -> 初步读回。

只读预检见 tools/_precheck_haimian329.py；清单见 tools/_haimian329_data.py；
截图识读证据见 tools/_verify_haimian329_ocr.py + tools/_crops_haimian329/。
本次不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table（演练会复现）。
"""
import datetime
import os
import re
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _haimian329_data import (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME,
                             ROWS, EXPECTED_CODE_BY_ROW, NULL_QTY_ROWS,
                             BASELINE_TOTAL, BASELINE_CAT, BASELINE_CATEGORIES,
                             EXPECTED_TOTAL, EXPECTED_CAT, EXPECTED_CATEGORIES)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_haimian329_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构 / 算术断言 --------------------------------------------
print('=== 21-row checklist (category 179 / 050201) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-4s | %-12s | %-20s | %-2s | %-11s | %-7s | %-10s' % (
        no, code, name, spec, model, base, aux,
        'NULL' if stock is None else stock, auxq or 'NULL'))

assert len(ROWS) == 21, 'ABORT: row count'
assert [r[0] for r in ROWS] == list(range(1, 22)), 'ABORT: row numbers'
codes = [r[1] for r in ROWS]
assert len(set(codes)) == 21, 'ABORT: duplicate codes'
assert sorted(codes) == ['050201%02d' % i for i in range(1, 22)], 'ABORT: code set 01..21'
assert all(r[1].startswith(CATEGORY_CODE) and len(r[1]) == 8 for r in ROWS), 'ABORT: prefix'
assert all(r[1] == EXPECTED_CODE_BY_ROW[r[0]] for r in ROWS), 'ABORT: row->code map (shuffled!)'
assert all(r[2] == '海绵' and r[5] == '码' and r[3] and r[4] for r in ROWS), \
    'ABORT: name/base_unit/spec/model'
assert all(r[6].startswith('1支=') and r[6].endswith('码') for r in ROWS), 'ABORT: aux_unit'
for r in ROWS:
    for s in (r[2], r[3], r[4], r[5], r[6], r[8]):
        if s is not None:
            assert ' ' not in s and '\u3000' not in s, 'ABORT: unexpected space row %d' % r[0]
            assert '（' not in s and '）' not in s, 'ABORT: full-width paren row %d' % r[0]

# 规格/型号后缀：前 10 行「加密」，后 11 行「黑加密」
for r in ROWS[:10]:
    assert r[3].endswith('加密') and '黑' not in r[3], 'ABORT: spec suffix row %d' % r[0]
    assert r[4].endswith('加密') and '黑' not in r[4], 'ABORT: model suffix row %d' % r[0]
for r in ROWS[10:]:
    assert r[3].endswith('黑加密') and r[4].endswith('黑加密'), \
        'ABORT: 黑加密 suffix row %d' % r[0]

# 型号里的每支码数 与 aux_unit 一致
for r in ROWS:
    m = re.search(r'\*([0-9]+(?:\.[0-9]+)?)y', r[4])
    a = re.search(r'1支=([0-9]+(?:\.[0-9]+)?)码', r[6])
    assert m and a and float(m.group(1)) == float(a.group(1)), \
        'ABORT: model/aux_unit mismatch row %d (%s vs %s)' % (r[0], r[4], r[6])

# 空值成对
for r in ROWS:
    assert (r[0] in NULL_QTY_ROWS) == (r[7] is None) == (r[8] is None), \
        'ABORT: NULL pairing row %d' % r[0]

# 算术自检：库存数量 = 支数 x 每支码数 + 散码
def parse_auxq(s):
    m = re.fullmatch(r'(\d+)支([0-9]+(?:\.[0-9]+)?)码', s)
    if m:
        return int(m.group(1)), float(m.group(2))
    m = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)码', s)
    if m:
        return 0, float(m.group(1))
    raise AssertionError('unparsable aux_quantity: %r' % s)

checked = 0
for r in ROWS:
    if r[7] is None:
        continue
    per = float(re.search(r'1支=([0-9]+(?:\.[0-9]+)?)码', r[6]).group(1))
    pieces, loose = parse_auxq(r[8])
    expected = pieces * per + loose
    assert abs(expected - float(r[7])) < 1e-6, \
        'ABORT: arithmetic row %d: %d*%s+%s=%s but stock=%s' % (
            r[0], pieces, per, loose, expected, r[7])
    checked += 1
print('STRUCTURE PASS | arithmetic verified on %d rows with quantities | '
      'NULL qty rows = %s' % (checked, NULL_QTY_ROWS))
print('  NOTE: codes shuffled by row (13=05020120, 20=05020121, 21=05020119); set is 01..21')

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

a = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
tables = [t for (t,) in a.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
for t in tables:
    na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if na != nb:
        fail('backup table row mismatch: %s live=%d bak=%d' % (t, na, nb))
BASE = {
    'total_p': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat179': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
a.close()
b.close()
print('BACKUP BASE =', BASE, '| tables compared =', len(tables))
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat179'] != BASELINE_CAT or BASE['total_c'] != BASELINE_CATEGORIES):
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
              ' preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')


def values(r):
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, None, 1)


mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat179': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                          (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat179'] = EXPECTED_CAT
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
    node = cur.execute('SELECT id, category_code, category_name, parent_id, level '
                       'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, 59, 4):
        fail('category node 179 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                   codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat179=%d), refusing to write'
             % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 21 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat179=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat179 %d -> %d'
          % (before, after, before_cat, n_cat))
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()

# ---- 5. 初步读回（独立进程复核见 _verify_haimian329.py）-------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
got = v.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_id',
                (CATEGORY_ID,)).fetchall()
print('=== POST-INSERT QUICK CHECK ===')
print('rows in cat179 =', len(got))
print('codes =', [x['product_code'] for x in got])
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_ids =', [x['product_id'] for x in got])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
