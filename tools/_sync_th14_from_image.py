# -*- coding: utf-8 -*-
"""弹力胶1.4：36行按编号幂等同步「商品名称 + 规格」。
编号已全部存在 -> 不插入；只 UPDATE product_name/specification 两列，其他列一律不动。
流程：清单断言 -> WAL 备份 -> 内存副本演练 -> 单事务断言写入 -> 初步读回。
清单 tools/_th14_data.py；识读证据 tools/_verify_th14_ocr.py + tools/_crops_th14/。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _th14_data import ROWS

DB = r'D:/WORKLOG-APP/worklog.db'
CATEGORY_ID = 138
CATEGORY_CODE = '020601'
CATEGORY_NAME = '弹力胶1.4'
PARENT_ID = 31
LEVEL = 4
BASELINE_TOTAL = 1903
BASELINE_CAT = 36
BASELINE_CATEGORIES = 206
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_th14_backup_path.txt'
# 除 name/spec 外必须逐字不变的所有列
FROZEN_COLS = ['product_id', 'product_code', 'category_id', 'model', 'barcode',
               'cost_price', 'base_unit', 'aux_unit', 'conversion_rate',
               'stock_quantity', 'aux_quantity', 'preset_price', 'status',
               'created_at', 'updated_at']


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单断言 ----------------------------------------------------------
print('=== 36-row checklist (cat 138 / 020601 弹力胶1.4) ===')
for i, (code, name, spec) in enumerate(ROWS, 1):
    print('%3d | %s | %-14s | %s' % (i, code, name, spec))
assert len(ROWS) == 36, 'ABORT: rows'
codes = [r[0] for r in ROWS]
assert len(set(codes)) == 36, 'ABORT: duplicate codes in checklist'
assert sorted(codes) == ['020601%02d' % i for i in range(1, 38) if i != 34], \
    'ABORT: code set must be 01..37 minus 34'
assert all(r[1] and r[2] for r in ROWS), 'ABORT: empty name/spec'
# 清单内 (name,spec) 唯一（唯一索引 uk_product_name_spec 要求）
pairs = [(r[1], r[2]) for r in ROWS]
assert len(set(pairs)) == 36, 'ABORT: duplicate (name,spec) in checklist'
print('STRUCTURE PASS | 36 codes 01..37-minus-34, 36 unique (name,spec)')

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

# ---- 3. 内存副本演练 ------------------------------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.row_factory = sqlite3.Row
# 演练前快照：按 code 取全部列
SNAP_SQL = ('SELECT %s FROM product WHERE product_code=?'
            % ','.join(['product_code', 'product_name', 'specification'] + FROZEN_COLS))
before_snap = {r['product_code']: dict(r)
               for r in (mem.execute(SNAP_SQL, (c,)).fetchone() for c in codes)}
if any(v is None for v in before_snap.values()):
    fail('rehearsal: some codes missing in backup')

mem.execute('PRAGMA foreign_keys = ON')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
node = cur.execute('SELECT id, category_code, category_name, parent_id, level '
                   'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
node = tuple(node) if node is not None else None
if node != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, PARENT_ID, LEVEL):
    fail('rehearsal: category node changed: %r' % (node,))
# 每个 code 必须恰好 1 行且在本节点
for c in codes:
    n = cur.execute('SELECT COUNT(*) FROM product WHERE product_code=? AND category_id=?',
                    (c, CATEGORY_ID)).fetchone()[0]
    if n != 1:
        fail('rehearsal: code %s count/cat mismatch: %d' % (c, n))
affected = 0
for code, name, spec in ROWS:
    cur.execute('UPDATE product SET product_name=?, specification=? '
                'WHERE product_code=? AND category_id=?',
                (name, spec, code, CATEGORY_ID))
    affected += cur.rowcount
if affected != 36:
    fail('rehearsal affected=%d != 36' % affected)
mem.commit()
# 演练后校验：name/spec 命中清单；FROZEN_COLS 逐字不变
after_snap = {r['product_code']: dict(r)
              for r in (mem.execute(SNAP_SQL, (c,)).fetchone() for c in codes)}
mismatch = []
for code, name, spec in ROWS:
    af = after_snap[code]
    if af['product_name'] != name or (af['specification'] or '') != spec:
        mismatch.append((code, 'NAME_SPEC', (before_snap[code]['product_name'],
                                             before_snap[code]['specification']),
                         (af['product_name'], af['specification'])))
    for col in FROZEN_COLS:
        if before_snap[code][col] != af[col]:
            mismatch.append((code, col, before_snap[code][col], af[col]))
print('REHEARSAL mismatch =', mismatch)
if mismatch:
    fail('rehearsal: unexpected field change: %r' % mismatch[:5])
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != BASE:
    fail('rehearsal state drifted: got %r expect %r' % (reh, BASE))
mem.close()
print('REHEARSAL PASSED | affected=36, all frozen cols unchanged')

# ---- 4. 生产库单事务写入 --------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = ON')
print('LIVE foreign_keys =', con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    node = cur.execute('SELECT id, category_code, category_name, parent_id, level '
                       'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
    node = tuple(node) if node is not None else None
    if node != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, PARENT_ID, LEVEL):
        fail('live: category node changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    n_target = cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)'
                           % ph, codes).fetchone()[0]
    if n_target != 36:
        fail('live: target codes count=%d != 36' % n_target)
    for c in codes:
        n = cur.execute('SELECT COUNT(*) FROM product WHERE product_code=? AND '
                        'category_id=?', (c, CATEGORY_ID)).fetchone()[0]
        if n != 1:
            fail('live: code %s count/cat mismatch %d' % (c, n))
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat=%d)' % (before, before_cat))
    affected = 0
    for code, name, spec in ROWS:
        cur.execute('UPDATE product SET product_name=?, specification=? '
                    'WHERE product_code=? AND category_id=?',
                    (name, spec, code, CATEGORY_ID))
        affected += cur.rowcount
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    after_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (CATEGORY_ID,)).fetchone()[0]
    if affected != 36 or after != BASELINE_TOTAL or after_cat != BASELINE_CAT:
        con.rollback()
        fail('live write count wrong (affected=%d total=%d cat=%d), rolled back'
             % (affected, after, after_cat))
    con.commit()
    print('UPDATE affected =', affected, '| product %d->%d | cat138 %d->%d'
          % (before, after, before_cat, after_cat))
except SystemExit:
    con.rollback(); raise
except Exception:
    con.rollback(); raise
finally:
    con.close()

# ---- 5. 初步读回 ----------------------------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
ok = 0
for code, name, spec in ROWS:
    r = v.execute('SELECT product_name, specification FROM product WHERE product_code=?',
                  (code,)).fetchone()
    if r and r['product_name'] == name and (r['specification'] or '') == spec:
        ok += 1
print('POST-CHECK name/spec match =', ok, '/ 36')
print('integrity =', v.execute('PRAGMA integrity_check').fetchone()[0])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
