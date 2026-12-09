# -*- coding: utf-8 -*-
"""珍珠棒 11 行新增：清单断言 -> WAL 备份 -> 内存副本演练
-> 单事务断言写入 -> 初步读回。

只读预检已确认：0503xx 编号 0 行、category 60 0 行、珍珠棒品名 0 行。
不删除任何行、不改分类表/schema/product_units/历史单据。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _zzb_data import (ROWS, EXPECTED_CODES, CATEGORY_ID, CATEGORY_CODE,
                       CATEGORY_NAME, PARENT_ID, LEVEL,
                       BASELINE_TOTAL, BASELINE_CAT, EXPECTED_TOTAL, EXPECTED_CAT)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_zzb_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 显式清单 + 结构断言 -----------------------------------------------
print('=== 11-row checklist (category 60 / 0503 珍珠棒) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%2d | %s | %-6s | %-14s | %-20s | %-2s | %s' % (
        no, code, name, spec, model or 'NULL', base, aux))

assert len(ROWS) == 11 and [r[0] for r in ROWS] == list(range(1, 12)), 'ABORT: rows'
codes = [r[1] for r in ROWS]
assert sorted(codes) == EXPECTED_CODES, 'ABORT: code set 01..11'
assert all(r[1].startswith('0503') and len(r[1]) == 6 for r in ROWS), 'ABORT: prefix'
# 行序乱序映射：行9=050311、行10=050309、行11=050310
assert codes[8:] == ['050311', '050309', '050310'], 'ABORT: out-of-order tail map'
# 唯一索引 (name, spec) 全库唯一
pairs = [(r[2], r[3]) for r in ROWS]
assert len(set(pairs)) == 11, 'ABORT: duplicate (name,spec) in checklist'
assert all('（' not in r[3] and '：' not in r[3] for r in ROWS), 'ABORT: fullwidth in spec'
print('STRUCTURE PASS | codes 01..11 (row9=11,row10=09,row11=10) | 11 unique (name,spec)')

# ---- 2. WAL 在线备份 ------------------------------------------------------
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
    'total': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                     (CATEGORY_ID,)).fetchone()[0],
    'prefix': b.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0503%'").fetchone()[0],
    'categories': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
a.close()
b.close()
print('BACKUP BASE =', BASE, '| tables compared =', len(tables))
if (BASE['integrity'] != 'ok' or BASE['total'] != BASELINE_TOTAL
        or BASE['cat'] != BASELINE_CAT or BASE['prefix'] != 0):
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
if probe_err and 'FOREIGN KEY constraint failed' in probe_err:
    USE_FK = False
    print('REHEARSAL probe FK=ON blocked:', repr(probe_err), '-> use FK=OFF')
elif probe_err:
    fail('unexpected FK=ON probe error: %r' % probe_err)
else:
    USE_FK = True
    print('REHEARSAL probe FK=ON OK -> use FK=ON')

# 2026-12-05: stock_quantity / aux_quantity 已退役(阶段 8 / 2026-11-21)——
# 数量的唯一真来源是 product_stock(当前余额)+ stock_ledger(流水),
# 建档脚本不再写这两列(留 NULL)。期初数请到「库存」模块录入。
INSERT_SQL = ('INSERT INTO product '
              '(product_code, product_name, category_id, specification, model, '
              ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
              ' preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)')


def values(r):
    # r = (no, code, name, spec, model, base, aux, stock, auxq)
    # stock / auxq 是目录图上抄的期初数,退役列已不入库(见上方 INSERT_SQL 注释),
    # 但仍解包出来做字段数自检 —— 数据源结构漂移时要立刻炸,而不是静默写错列。
    no, code, name, spec, model, base, aux, _stock, _auxq = r
    assert no >= 1, '行号必须从 1 开始: %r' % (r,)
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, None, 1)


mem.execute('PRAGMA foreign_keys = %d' % (1 if USE_FK else 0))
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
node = cur.execute('SELECT id, category_code, category_name, parent_id, level '
                   'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
if node != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, PARENT_ID, LEVEL):
    fail('category node changed: %r' % (node,))
ph = ','.join('?' * len(codes))
if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
               codes).fetchone()[0]:
    fail('target codes already exist')
for r in ROWS:
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_name=? AND '
                   "COALESCE(specification,'')=?", (r[2], r[3])).fetchone()[0]:
        fail('(name,spec) collision at row %d' % r[0])
affected = 0
for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
    affected += cur.rowcount
mem.commit()
reh = {
    'total': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'prefix': mem.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0503%'").fetchone()[0],
    'categories': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL affected =', affected, '| state =', reh)
expect = dict(BASE)
expect['total'] = EXPECTED_TOTAL
expect['cat'] = EXPECTED_CAT
expect['prefix'] = 11
if affected != 11 or reh != expect:
    fail('rehearsal state unexpected: got %r expect %r (affected=%d)'
         % (reh, expect, affected))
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
        fail('category node changed in live')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat=%d)' % (before, before_cat))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                   codes).fetchone()[0]:
        fail('target codes exist in live')
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    after_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (CATEGORY_ID,)).fetchone()[0]
    if affected != 11 or after != EXPECTED_TOTAL or after_cat != EXPECTED_CAT:
        con.rollback()
        fail('write count incorrect (affected=%d total=%d cat=%d), rolled back'
             % (affected, after, after_cat))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat60 %d -> %d'
          % (before, after, before_cat, after_cat))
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
print('=== POST-INSERT QUICK CHECK ===')
for r in v.execute('SELECT product_id, product_code, product_name, specification, '
                   'model, base_unit, aux_unit '
                   'FROM product WHERE category_id=60 ORDER BY product_code'):
    print(tuple(r))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
