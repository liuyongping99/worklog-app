# -*- coding: utf-8 -*-
"""特规海绵 36 行「新增」：清单断言 -> WAL 备份 -> 内存副本演练
-> 单事务断言写入 -> 初步读回。

只读预检 tools/_precheck_tegui.py；清单 tools/_tegui_data.py；
识读证据 tools/_verify_tegui_ocr.py + tools/_crops_tegui/。
不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。

⚠ 本次 product DDL 已被外部改动：weight_category_id 的悬空 FK 已移除，
仅剩 category_id -> product_categories。故 FK 模式由演练中 probe 结果决定，
不再硬编码 FK=OFF。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _tegui_data import (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME,
                         ROWS, EXPECTED_CODE_BY_ROW, YARD_ROWS, MODEL_ROWS,
                         NULL_SPEC_ROWS, BASELINE_TOTAL, BASELINE_CAT,
                         BASELINE_CATEGORIES, EXPECTED_TOTAL, EXPECTED_CAT,
                         EXPECTED_CATEGORIES)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_tegui_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 36-row checklist (category 183 / 050202 特规海绵) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-18s | %-18s | %-10s | %-2s | %-11s' % (
        no, code, name, spec or 'NULL', model or 'NULL', base, aux))

assert len(ROWS) == 36 and [r[0] for r in ROWS] == list(range(1, 37)), 'ABORT: rows'
codes = [r[1] for r in ROWS]
assert len(set(codes)) == 36, 'ABORT: duplicate codes'
assert sorted(codes) == ['050205%02d' % i for i in range(1, 37)], 'ABORT: code set 01..36'
assert all(r[1].startswith('050205') and len(r[1]) == 8 for r in ROWS), 'ABORT: prefix'
assert all(r[1] == EXPECTED_CODE_BY_ROW[r[0]] for r in ROWS), 'ABORT: row->code map'
assert all(r[7] is None and r[8] is None for r in ROWS), 'ABORT: stock/auxq must be NULL'

# 空格按图原样：行1/2-28 一处，行29/30 两处，行31-36 无空格
for r in ROWS:
    want = 2 if r[0] in (29, 30) else 0 if r[0] >= 31 else 1
    assert r[2].count(' ') == want, 'ABORT: space count row %d (%r)' % (r[0], r[2])
    for s in (r[2], r[3], r[4], r[5], r[6]):
        if s is not None:
            assert '\u3000' not in s and '（' not in s and '）' not in s, \
                'ABORT: full-width char row %d' % r[0]

# 单位分流 + 型号/规格非空模式
for r in ROWS:
    if r[0] in YARD_ROWS:
        assert (r[5], r[6]) == ('码', '1支=188码'), 'ABORT: yard unit row %d' % r[0]
    else:
        assert (r[5], r[6]) == ('张', '1张'), 'ABORT: sheet unit row %d' % r[0]
    assert (r[4] == '1.5m*2m') == (r[0] in MODEL_ROWS), 'ABORT: model row %d' % r[0]
    if r[0] in NULL_SPEC_ROWS:
        assert r[3] is None, 'ABORT: spec should be NULL row %d' % r[0]
    elif r[0] in YARD_ROWS:
        assert r[3] == '黑色', 'ABORT: color spec row %d' % r[0]
    else:
        assert r[3] and ('米' in r[3] or '#' in r[3]), 'ABORT: spec row %d' % r[0]
print('STRUCTURE PASS | spaces preserved (1/2/0), 188码 fixed, model m lower-case')
print('  NOTE: codes shuffled (row10=05020527, row30=05020532, row32=05020535...); set is 01..36')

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
    'cat183': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
a.close()
b.close()
print('BACKUP BASE =', BASE, '| tables compared =', len(tables))
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat183'] != BASELINE_CAT or BASE['total_c'] != BASELINE_CATEGORIES):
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
    print('REHEARSAL probe FK=ON OK (dangling FK already fixed) -> use FK=ON')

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
    'cat183': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                          (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat183'] = EXPECTED_CAT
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
    if node != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, 59, 4):
        fail('category node 183 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                   codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat183=%d), refusing to write'
             % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 36 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat183=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat183 %d -> %d'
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
print('rows in cat183 =', len(got))
print('codes =', [x['product_code'] for x in got])
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_ids =', [x['product_id'] for x in got])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
