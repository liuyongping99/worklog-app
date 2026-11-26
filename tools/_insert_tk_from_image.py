# -*- coding: utf-8 -*-
"""TK 分类 5 行「新增」：清单断言 -> WAL 备份 -> 内存副本演练
-> 单事务断言写入 -> 初步读回。

只读预检：sqlite 直查（节点/编号/唯一索引/冲突）；清单 tools/_tk_data.py；
识读证据 tools/_verify_tk_ocr.py + tools/_crops_tk/。
不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。
FK 仅 category_id（悬空已外部修复），FK 模式由演练 probe 决定。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _tk_data import (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, PARENT_ID, LEVEL,
                      ROWS, EXPECTED_SPEC_BY_ROW,
                      BASELINE_TOTAL, BASELINE_CAT, BASELINE_CATEGORIES,
                      EXPECTED_TOTAL, EXPECTED_CAT)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_tk_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 5-row checklist (category 96 / 0715 TK) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-10s | %-8s | %-2s | %-4s | %s' % (
        no, code, name, spec, model or 'NULL', base, aux))

assert len(ROWS) == 5 and [r[0] for r in ROWS] == list(range(1, 6)), 'ABORT: rows'
codes = [r[1] for r in ROWS]
assert len(set(codes)) == 5, 'ABORT: duplicate codes'
assert sorted(codes) == ['0715%02d' % i for i in range(1, 6)], 'ABORT: code set 01..05'
assert all(r[1].startswith('0715') and len(r[1]) == 6 for r in ROWS), 'ABORT: prefix'
assert all(r[1] == '0715%02d' % r[0] for r in ROWS), 'ABORT: row->code map (in order)'

for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    assert name == 'TK猪皮纹' and base == '码' and aux == '1码', \
        'ABORT: name/unit row %d' % no
    assert spec == EXPECTED_SPEC_BY_ROW[no], 'ABORT: spec row %d' % no
    assert model is None and stock is None and auxq is None, \
        'ABORT: null cols row %d' % no
    assert ' ' not in spec and '\u3000' not in spec, 'ABORT: space row %d' % no
print('STRUCTURE PASS | codes 01..05 in row order, all name/unit/spec fixed, null cols')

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
    if a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0] != \
            b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]:
        fail('backup table row mismatch: %s' % t)
BASE = {
    'total_p': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                     (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
a.close()
b.close()
print('BACKUP BASE =', BASE, '| tables compared =', len(tables))
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat'] != BASELINE_CAT or BASE['total_c'] != BASELINE_CATEGORIES):
    fail('backup baseline unexpected: %r' % (BASE,))

# ---- 3. 内存副本演练（FK 模式由 probe 决定）-------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.execute('PRAGMA foreign_keys = ON')
probe_err = ''
try:
    mem.execute('INSERT INTO product (product_code, product_name, category_id, status) '
                'VALUES (?,?,?,?)', ('_PROBE_', '_PROBE_', CATEGORY_ID, 1))
except sqlite3.Error as e:
    probe_err = str(e)
mem.rollback()
if probe_err and 'no such table' in probe_err:
    USE_FK = False
    print('REHEARSAL probe FK=ON blocked:', repr(probe_err), '-> use FK=OFF')
elif probe_err:
    fail('unexpected FK=ON probe error: %r' % probe_err)
else:
    USE_FK = True
    print('REHEARSAL probe FK=ON OK -> use FK=ON')

INSERT_SQL = ('INSERT INTO product '
              '(product_code, product_name, category_id, specification, model, '
              ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
              ' preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')


def values(r):
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, None, 1)


mem.execute('PRAGMA foreign_keys = %d' % (1 if USE_FK else 0))
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat'] = EXPECTED_CAT
if reh != expect:
    fail('rehearsal state unexpected: got %r expect %r' % (reh, expect))
mem.close()
print('REHEARSAL PASSED (FK=%d)' % USE_FK)

# ---- 4. 生产库单事务写入 --------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = %d' % (1 if USE_FK else 0))
print('LIVE connection foreign_keys =', con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    node = cur.execute('SELECT id, category_code, category_name, parent_id, level '
                       'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, PARENT_ID, LEVEL):
        fail('category node 96 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                   codes).fetchone()[0]:
        fail('target codes already exist')
    # 唯一索引断言：(name, spec) 在库内均不存在
    for r in ROWS:
        no, code, name, spec = r[0], r[1], r[2], r[3]
        if cur.execute('SELECT COUNT(*) FROM product WHERE product_name=? AND '
                       'COALESCE(specification,\'\')=?', (name, spec)).fetchone()[0]:
            fail('(name,spec) already exists at row %d' % no)
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat=%d), refusing to write'
             % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 5 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat96 %d -> %d'
          % (before, after, before_cat, n_cat))
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()

# ---- 5. 初步读回 ----------------------------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
got = v.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_id',
                (CATEGORY_ID,)).fetchall()
print('=== POST-INSERT QUICK CHECK ===')
print('rows in cat96 =', len(got))
print('codes =', [x['product_code'] for x in got])
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_ids =', [x['product_id'] for x in got])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
