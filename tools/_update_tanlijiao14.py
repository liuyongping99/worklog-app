# -*- coding: utf-8 -*-
"""按截图更新「弹力胶1.4」(id=138 / 020601) 节点下的商品 —— 全量同步版

用户 2026-11-15 拍板：
  * 全量同步：更新已有 27 条 + 插入截图新增 9 条 => 节点最终 36 条
  * 以截图为准全覆盖：空白单元格清 NULL（含把 02060113 / 02060123 的库存清空）；
    02060123 规格 6厘->8厘、02060127 品名加「 片装」也按图改。
  * 只覆盖截图可见的 7 个业务字段（品名/规格/型号/基本单位/辅助单位/库存/辅助数量）；
    barcode/cost_price/conversion_rate/preset_price/status/created_at/updated_at
    不在截图范围内，一律保持库内原值（updated_at 无 ON UPDATE 触发器，不擅自改时间口径）。

Source: clipboard-2026-11-15T06-29-59-839Z-4cae0211.png
清单单一数据源: tools/_tanlijiao14_data.py
只读差异分析:   tools/_diff_tanlijiao14.py -> tools/_diff_tanlijiao14.out

安全链：清单自检 -> WAL 在线备份 -> 备份内存副本演练（FK=ON 复现悬空外键
-> FK=OFF 成功）-> 单事务 27 UPDATE + 9 INSERT -> 逐字段读回 -> 独立进程复核。
FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table；不改 schema。
"""
import datetime
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tanlijiao14_data import (ROWS, self_check, CATEGORY_ID, CATEGORY_NAME,
                               CATEGORY_CODE, EXISTING_CODES, NEW_CODES)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP

UPDATE_SQL = ('UPDATE product SET product_name=?, specification=?, model=?, '
              'base_unit=?, aux_unit=?, stock_quantity=?, aux_quantity=? '
              'WHERE product_code=? AND category_id=?')
INSERT_SQL = ('INSERT INTO product '
              '(product_code, product_name, category_id, specification, model, '
              ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
              ' stock_quantity, aux_quantity, preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)')


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


def up_values(r):
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (name, spec, model, base, aux, stock, auxq, code, CATEGORY_ID)


def ins_values(r):
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)


def apply_changes(cur):
    """在给定连接/游标上执行 27 UPDATE + 9 INSERT，返回 (n_up, n_ins)。"""
    by_code = {r[1]: r for r in ROWS}
    n_up = n_ins = 0
    for code in EXISTING_CODES:
        cur.execute(UPDATE_SQL, up_values(by_code[code]))
        if cur.rowcount != 1:
            fail('UPDATE %s rowcount=%d (expect 1)' % (code, cur.rowcount))
        n_up += cur.rowcount
    for code in NEW_CODES:
        cur.execute(INSERT_SQL, ins_values(by_code[code]))
        if cur.rowcount != 1:
            fail('INSERT %s rowcount=%d (expect 1)' % (code, cur.rowcount))
        n_ins += cur.rowcount
    return n_up, n_ins


# ---- 1. 清单自检 ----------------------------------------------------------
non_null, codes = self_check()
print('CHECKLIST: 36 rows / %d non-null stock / arithmetic ALL PASS' % non_null)
print('  UPDATE %d codes: %s..%s' % (len(EXISTING_CODES), EXISTING_CODES[0], EXISTING_CODES[-1]))
print('  INSERT %d codes: %s' % (len(NEW_CODES), NEW_CODES))
assert sorted(EXISTING_CODES + NEW_CODES) == sorted(codes)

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
base_state = {
    'product': b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat138': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                        (CATEGORY_ID,)).fetchone()[0],
    'categories': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
}
print('BACKUP baseline =', base_state)
if base_state != {'product': 1407, 'cat138': 27, 'categories': 206, 'integrity': 'ok'}:
    fail('unexpected backup baseline; refuse to write')
b.close()

# ---- 3. 备份内存副本演练 --------------------------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.execute('PRAGMA foreign_keys = ON')
probe = mem.cursor()
fk_errors = {}
for label, sql, args in [
    ('UPDATE', UPDATE_SQL, up_values(ROWS[0])),
    ('INSERT', INSERT_SQL, ins_values(next(r for r in ROWS if r[1] in NEW_CODES))),
]:
    try:
        probe.execute(sql, args)
        fk_errors[label] = ''
        mem.rollback()
    except sqlite3.Error as e:
        fk_errors[label] = str(e)
        mem.rollback()
print('REHEARSAL FK=ON errors =', {k: v or '(none)' for k, v in fk_errors.items()})
if 'product_weight_categories' not in fk_errors['INSERT']:
    fail('expected dangling-FK error on INSERT did not appear; refusing to bypass FK blindly')
mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
n_up, n_ins = apply_changes(cur)
mem.commit()
reh = {
    'n_up': n_up, 'n_ins': n_ins,
    'product': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat138': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                          (CATEGORY_ID,)).fetchone()[0],
    'categories': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'n_up': 27, 'n_ins': 9, 'product': 1416, 'cat138': 36,
           'categories': 206, 'integrity': 'ok', 'fk_violations': 5}:
    fail('rehearsal did not produce expected state')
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
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 31, 4):
        fail('category node 138 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    existing = [r[0] for r in cur.execute(
        'SELECT product_code FROM product WHERE product_code IN (%s)' % ph, codes)]
    if sorted(existing) != sorted(EXISTING_CODES):
        fail('pre-write code set mismatch: %r' % (existing,))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s) '
                   'AND category_id<>?' % ph, codes + [CATEGORY_ID]).fetchone()[0]:
        fail('some target codes belong to another category')
    if cur.execute('SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL'
                   ).fetchone()[0] != 0:
        fail('weight_category_id has non-NULL values; abort per SOP')
    if cur.execute('SELECT COUNT(*) FROM voice_phrase_mapping').fetchone()[0] != 0:
        fail('voice_phrase_mapping is not empty; abort per SOP')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0]
    before_c = cur.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0]
    if (before, before_cat, before_c) != (1407, 27, 206):
        fail('unexpected live baseline %r' % ((before, before_cat, before_c),))
    n_up, n_ins = apply_changes(cur)
    after_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    after_c = cur.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0]
    if (n_up, n_ins, after, after_cat, after_c) != (27, 9, 1416, 36, 206):
        con.rollback()
        fail('write count incorrect %r, rolled back' %
             ((n_up, n_ins, after, after_cat, after_c),))
    con.commit()
    print('WRITE: UPDATE=%d INSERT=%d | product %d -> %d | cat138 %d -> %d' %
          (n_up, n_ins, before, after, before_cat, after_cat))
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
got = {x['product_code']: dict(x) for x in v.execute(
    'SELECT * FROM product WHERE category_id=?', (CATEGORY_ID,))}
print('=== POST-WRITE FIELD-BY-FIELD VERIFY ===')
print('cat138 rows =', len(got))
FIELDS = [('product_name', 2), ('specification', 3), ('model', 4),
          ('base_unit', 5), ('aux_unit', 6), ('aux_quantity', 8)]
mismatches = []
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if code not in got:
        mismatches.append((code, 'MISSING', None, None))
        continue
    g = got[code]
    for field, idx in FIELDS:
        if g[field] != r[idx]:
            mismatches.append((code, field, g[field], r[idx]))
    if stock is None:
        if g['stock_quantity'] is not None:
            mismatches.append((code, 'stock_quantity', g['stock_quantity'], None))
    elif g['stock_quantity'] is None or abs(g['stock_quantity'] - stock) > 1e-6:
        mismatches.append((code, 'stock_quantity', g['stock_quantity'], stock))
    if g['category_id'] != CATEGORY_ID or g['status'] != 1:
        mismatches.append((code, 'category/status', g['category_id'], g['status']))
    for f in ('barcode', 'cost_price', 'conversion_rate', 'preset_price'):
        if g[f] is not None:
            mismatches.append((code, f, g[f], None))
print('MISMATCHES =', mismatches)
uniq = v.execute('SELECT COUNT(*), COUNT(DISTINCT product_code) FROM product').fetchone()
print('all codes unique =', (uniq[0], uniq[1]))
print('integrity =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('updated_at distinct (should stay 2026-09-23 for old rows) =',
      sorted(set(x[0] for x in v.execute(
          'SELECT updated_at FROM product WHERE category_id=?', (CATEGORY_ID,)))))
print('--- read-back (36) ---')
for code in sorted(got):
    g = got[code]
    print(' ', g['product_id'], code, repr(g['product_name']),
          repr(g['specification']), 'model=', repr(g['model']),
          g['base_unit'], g['aux_unit'], g['stock_quantity'], repr(g['aux_quantity']))
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
