# -*- coding: utf-8 -*-
"""卷装海绵324（中密）13 行「新增」：清单断言 -> WAL 备份 -> 内存副本演练
-> 单事务断言写入 -> 初步读回。

只读预检 tools/_precheck_324.py；清单 tools/_324_data.py；
识读证据 tools/_verify_324_ocr.py + tools/_crops_324/。
不删除任何行、不改分类表、不改 schema、不动 product_units、不改历史单据。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _324_data import (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, PARENT_ID, LEVEL,
                       ROWS, EXPECTED_CODE_BY_ROW, BLACK_ROWS, STOCK_ROWS,
                       AUXQ_PIECE_ROWS, YARD_BY_ROW,
                       BASELINE_TOTAL, BASELINE_CAT, BASELINE_CATEGORIES,
                       EXPECTED_TOTAL, EXPECTED_CAT)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
BAK_PTR = r'D:\WORKLOG-APP\tools\_324_backup_path.txt'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 + 结构断言 ---------------------------------------------------
print('=== 13-row checklist (category 180 / 050204 卷装海绵324（中密）) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %s | %-12s | %-16s | %-9s | %-7s | %s' % (
        no, code, spec, model, aux, '' if stock is None else stock, auxq or 'NULL'))

assert len(ROWS) == 13 and [r[0] for r in ROWS] == list(range(1, 14)), 'ABORT: rows'
codes = [r[1] for r in ROWS]
assert len(set(codes)) == 13, 'ABORT: duplicate codes'
assert codes == ['050204%02d' % i for i in range(1, 14)], 'ABORT: code set 01..13 in order'
assert all(r[1] == EXPECTED_CODE_BY_ROW[r[0]] for r in ROWS), 'ABORT: row->code map'

for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    assert name == '海绵' and base == '码', 'ABORT: name/base row %d' % no
    assert model and '*' in model and 'y' in model and '中密' in model, 'ABORT: model row %d' % no
    assert model.startswith(spec.split('中密')[0].split('黑')[0]), 'ABORT: spec/model prefix row %d' % no
    assert (no in BLACK_ROWS) == ('黑中密' in spec), 'ABORT: black row %d' % no
    assert ' ' not in spec and '（' not in spec and '）' not in spec, 'ABORT: space/paren row %d' % no
    assert aux == '1支=%d码' % YARD_BY_ROW[no], 'ABORT: aux row %d' % no
    # 库存/辅助数量必须同空同非空
    assert (stock is None) == (auxq is None), 'ABORT: stock/auxq null mismatch row %d' % no
    if stock is not None:
        assert (no in STOCK_ROWS), 'ABORT: unexpected stock row %d' % no
    else:
        assert no not in STOCK_ROWS, 'ABORT: missing stock row %d' % no
    if no in AUXQ_PIECE_ROWS:
        assert auxq and auxq.startswith('1支') and auxq.endswith('码') and '=' not in auxq, \
            'ABORT: auxq piece row %d' % no
    for s in (spec, model, aux, auxq):
        if s is not None:
            assert '\u3000' not in s, 'ABORT: ideographic space row %d' % no
# 行9 明示：辅助单位 17 与型号 47 不一致，按图原样
assert ROWS[8][6] == '1支=17码' and '47y' in ROWS[8][4], 'ABORT: row9 discrepancy vanished'
print('STRUCTURE PASS | 13 codes in order, no space in spec, row9 17-vs-47 kept as-is')
# 算术自检：有库存行，库存 = 支数*每支码数 + 散码
checks = {
    1: (0, 137, 235), 2: (1, 32, 180), 4: (1, 87.5, 94),
    10: (0, 20, 180), 11: (0, 47, 94),
}
for no, (pcs, rest, per) in checks.items():
    stock = ROWS[no-1][7]
    assert abs(stock - (pcs*per + rest)) < 1e-9, 'ABORT: arithmetic row %d' % no
    print('  row%2d: %d*%d + %s = %s OK' % (no, pcs, per, rest, stock))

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
    'uk_name_spec': b.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
                              "AND name='uk_product_name_spec'").fetchone()[0],
}
a.close()
b.close()
print('BACKUP BASE =', BASE, '| tables compared =', len(tables))
if (BASE['integrity'] != 'ok' or BASE['total_p'] != BASELINE_TOTAL
        or BASE['cat'] != BASELINE_CAT or BASE['total_c'] != BASELINE_CATEGORIES
        or BASE['uk_name_spec'] != 1):
    fail('backup baseline unexpected: %r' % (BASE,))

# 用户 20:06 拍板：行7/行9 (品名,规格) 重复，全 13 行按图原样硬导入。
# 接受删除唯一索引 uk_product_name_spec，全库从此允许重复 (品名,规格)。
print('USER DECISION 20:06: DROP uk_product_name_spec, import all 13 rows as-is')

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
cur.execute('DROP INDEX uk_product_name_spec')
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
    'uk_name_spec': mem.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
                                "AND name='uk_product_name_spec'").fetchone()[0],
}
print('REHEARSAL =', reh)
expect = dict(BASE)
expect['total_p'] = EXPECTED_TOTAL
expect['cat'] = EXPECTED_CAT
expect['uk_name_spec'] = 0
if reh != expect:
    fail('rehearsal state unexpected: got %r expect %r' % (reh, expect))
# 演练中验证重复对确实存在且两条都写入
dups = mem.execute('SELECT product_name, COALESCE(specification,\'\') s, COUNT(*) n '
                   'FROM product GROUP BY product_name,s HAVING n>1').fetchall()
print('REHEARSAL duplicate (name,spec) pairs now =', [tuple(x) for x in dups])
assert any(x[1] == '10mm中密' and x[2] == 2 for x in dups), 'ABORT: expected dup pair missing'
mem.close()
print('REHEARSAL PASSED (FK=%d, index dropped)' % USE_FK)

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
        fail('category node 180 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                   codes).fetchone()[0]:
        fail('target codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    if before != BASELINE_TOTAL or before_cat != BASELINE_CAT:
        fail('live baseline drifted (total=%d cat=%d), refusing to write'
             % (before, before_cat))
    if cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
                   "AND name='uk_product_name_spec'").fetchone()[0] != 1:
        fail('uk_product_name_spec missing before write, refusing')
    cur.execute('DROP INDEX uk_product_name_spec')
    print('LIVE: DROP INDEX uk_product_name_spec (user decision 20:06)')
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 13 or n_cat != EXPECTED_CAT or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (affected=%d cat=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d | cat180 %d -> %d'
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
print('rows in cat180 =', len(got))
print('codes =', [x['product_code'] for x in got])
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('new product_ids =', [x['product_id'] for x in got])
v.close()
print('DONE | ROLLBACK COPY =', BAK)
