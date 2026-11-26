# -*- coding: utf-8 -*-
"""称斤高弹海绵 8 行「搬移覆盖」：WAL 备份 -> 内存副本演练
-> 显式清单 + 双断言事务 -> 初步读回。

用户 2026-11-25 拍板：截图 05020401..08 已被卷装海绵324（中密）分类占用，
按「搬移覆盖这 8 行」处理：product_id 2231..2238 从 180 搬到 182，
并把名称/规格/型号/基本单位/辅助单位/库存/辅助数量按截图更新。
324 分类保留 05020409..13 共 5 行；product 总数 1903 不变。

不改 schema / 不改索引 / 不改 product_units / 不改历史单据。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _cj_data import (ROWS, EXPECTED_CODES, EXPECTED_IDS, REMAIN_324_CODES,
                      SRC_CATEGORY_ID, DST_CATEGORY_ID, DST_CATEGORY_CODE,
                      DST_CATEGORY_NAME, DST_PARENT_ID, DST_LEVEL,
                      BASELINE_TOTAL, BASELINE_SRC, BASELINE_DST,
                      EXPECTED_SRC, EXPECTED_DST)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_cj_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 显式清单 + 结构断言 -----------------------------------------------
print('=== 8-row checklist (image -> category 182) ===')
for r in ROWS:
    row, code, name, spec, model, base, aux, stock, auxq, pid = r
    print('%2d | id=%d | %s | %-7s | %-12s | %-14s | %-2s | %-16s | %s | %s'
          % (row, pid, code, spec, model or 'NULL', aux, base,
             aux, stock, auxq or 'NULL'))

assert len(ROWS) == 8, 'ABORT: row count'
assert [r[1] for r in ROWS] == EXPECTED_CODES, 'ABORT: code list/order'
assert [r[9] for r in ROWS] == EXPECTED_IDS, 'ABORT: product_id list/order'
assert len(set(r[1] for r in ROWS)) == 8 and len(set(r[9] for r in ROWS)) == 8, 'ABORT: dup'
assert sorted(r[0] for r in ROWS) == list(range(1, 9)), 'ABORT: image row numbers 1..8'
assert all(r[2] == '称斤高弹海绵' and r[5] == '斤' for r in ROWS), 'ABORT: name/base_unit'
assert all(r[3].endswith('高密高弹') for r in ROWS), 'ABORT: spec suffix'
specs = [r[3] for r in ROWS]
assert len(set(specs)) == 8, 'ABORT: duplicate specs (unique index)'
assert [r[3] for r in ROWS] == [
    '15mm高密高弹', '3mm高密高弹', '6mm高密高弹', '5mm高密高弹',
    '10mm高密高弹', '8mm高密高弹', '4mm高密高弹', '12mm高密高弹'], 'ABORT: spec map'
assert all('（' not in r[3] and '）' not in r[3] for r in ROWS), 'ABORT: fullwidth paren'
expect_id_code_by_pid = {r[9]: r[1] for r in ROWS}
print('STRUCTURE PASS | 8 codes 01..08 | 8 ids 2231..2238 | spec set 3/4/5/6/8/10/12/15mm')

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
    'src': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                     (SRC_CATEGORY_ID,)).fetchone()[0],
    'dst': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                     (DST_CATEGORY_ID,)).fetchone()[0],
    'categories': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
a.close()
b.close()
print('BACKUP BASE =', BASE, '| tables compared =', len(tables))
if (BASE['integrity'] != 'ok' or BASE['total'] != BASELINE_TOTAL
        or BASE['src'] != BASELINE_SRC or BASE['dst'] != BASELINE_DST):
    fail('backup baseline unexpected: %r' % (BASE,))

# ---- 3. 内存副本演练（FK 模式由 probe 决定）-------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.execute('PRAGMA foreign_keys = ON')
probe_err = ''
try:
    # 纯 UPDATE 探针：把第一行的 category_id 临时设成自己（合法），验证 FK=ON 下 UPDATE 不被悬空 FK 阻挡
    mem.execute('UPDATE product SET category_id=category_id WHERE product_id=?',
                (EXPECTED_IDS[0],))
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

UPDATE_SQL = ('UPDATE product SET category_id=?, product_name=?, specification=?, '
              'model=?, base_unit=?, aux_unit=? '
              'WHERE product_id=? AND product_code=? AND category_id=?')


def values(r):
    row, code, name, spec, model, base, aux, _stock, _auxq, pid = r
    return (DST_CATEGORY_ID, name, spec, model, base, aux,
            pid, code, SRC_CATEGORY_ID)


mem.execute('PRAGMA foreign_keys = %d' % (1 if USE_FK else 0))
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
# 节点断言
node = cur.execute('SELECT id, category_code, category_name, parent_id, level '
                   'FROM product_categories WHERE id=?', (DST_CATEGORY_ID,)).fetchone()
if node != (DST_CATEGORY_ID, DST_CATEGORY_CODE, DST_CATEGORY_NAME,
            DST_PARENT_ID, DST_LEVEL):
    fail('category node 182 changed: %r' % (node,))
# 8 个 id 必须全在 180 且 code 对应
ids = EXPECTED_IDS
ph = ','.join('?' * len(ids))
got = cur.execute('SELECT product_id, product_code, category_id FROM product '
                  'WHERE product_id IN (%s)' % ph, ids).fetchall()
expect_id_code = {r[9]: r[1] for r in ROWS}
got_map = {x[0]: (x[1], x[2]) for x in got}
if len(got_map) != 8:
    fail('rehearsal id set incomplete: %r' % got_map)
for pid in ids:
    if got_map[pid] != (expect_id_code_by_pid[pid], SRC_CATEGORY_ID):
        fail('rehearsal id/code/category mismatch at %d: %r' % (pid, got_map[pid]))
# 324 分类剩余 5 行集合断言
remain = [x[0] for x in cur.execute(
    'SELECT product_code FROM product WHERE category_id=? AND product_id NOT IN (%s)'
    % ph, [SRC_CATEGORY_ID] + ids).fetchall()]
if sorted(remain) != sorted(REMAIN_324_CODES):
    fail('rehearsal 324 remainder mismatch: %r' % remain)
# 目标 (name,spec) 唯一断言
for r in ROWS:
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_name=? AND '
                   "COALESCE(specification,'')=? AND product_id<>?",
                   (r[2], r[3], r[9])).fetchone()[0]:
        fail('rehearsal (name,spec) collision at product_id %d' % r[9])
affected = 0
for r in ROWS:
    cur.execute(UPDATE_SQL, values(r))
    affected += cur.rowcount
mem.commit()
reh = {
    'total': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'src': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (SRC_CATEGORY_ID,)).fetchone()[0],
    'dst': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (DST_CATEGORY_ID,)).fetchone()[0],
    'categories': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL affected =', affected, '| state =', reh)
expect = dict(BASE)
expect['src'] = EXPECTED_SRC
expect['dst'] = EXPECTED_DST
if affected != 8 or reh != expect:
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
                       'FROM product_categories WHERE id=?', (DST_CATEGORY_ID,)).fetchone()
    if node != (DST_CATEGORY_ID, DST_CATEGORY_CODE, DST_CATEGORY_NAME,
                DST_PARENT_ID, DST_LEVEL):
        fail('category node 182 changed in live')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_src = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (SRC_CATEGORY_ID,)).fetchone()[0]
    before_dst = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (DST_CATEGORY_ID,)).fetchone()[0]
    if (before, before_src, before_dst) != (BASELINE_TOTAL, BASELINE_SRC, BASELINE_DST):
        fail('live baseline drifted: (%d,%d,%d)' % (before, before_src, before_dst))
    got = cur.execute('SELECT product_id, product_code, category_id FROM product '
                      'WHERE product_id IN (%s)' % ph, ids).fetchall()
    for x in got:
        if x[1] != expect_id_code_by_pid[x[0]] or x[2] != SRC_CATEGORY_ID:
            fail('live id/code/category mismatch: %r' % (x,))
    if len(got) != 8:
        fail('live id set incomplete: %r' % (got,))
    affected = 0
    for r in ROWS:
        cur.execute(UPDATE_SQL, values(r))
        affected += cur.rowcount
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    after_src = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (SRC_CATEGORY_ID,)).fetchone()[0]
    after_dst = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (DST_CATEGORY_ID,)).fetchone()[0]
    if affected != 8 or (after, after_src, after_dst) != (
            BASELINE_TOTAL, EXPECTED_SRC, EXPECTED_DST):
        con.rollback()
        fail('write count incorrect (affected=%d total=%d src=%d dst=%d), rolled back'
             % (affected, after, after_src, after_dst))
    con.commit()
    print('UPDATE affected =', affected, '| product %d -> %d | cat180 %d -> %d | cat182 %d -> %d'
          % (before, after, before_src, after_src, before_dst, after_dst))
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
print('=== POST-UPDATE QUICK CHECK ===')
for r in v.execute('SELECT product_id, product_code, product_name, specification, '
                   'model, base_unit, aux_unit '
                   'FROM product WHERE category_id=182 ORDER BY product_code'):
    print(tuple(r))
print('cat180 remaining =', [x[0] for x in v.execute(
    'SELECT product_code FROM product WHERE category_id=180 ORDER BY product_code')])
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
