# -*- coding: utf-8 -*-
"""露华里(cat=28) 全量替换：删除 23 条 + 插入截图 16 条（单事务原子）。

安全链：只读预检(tools/_precheck_luhuali.py) -> 共享清单 + 算术/结构断言
-> 零冲突/节点/删除清单断言 -> WAL 在线备份 -> 备份内存副本演练
-> 单事务 DELETE(显式 id) + INSERT -> 逐字段读回 -> 独立进程复核。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table；不改 schema。
删除用显式 product_id 清单 + category_id 双条件，禁止 LIKE 模糊删。
"""
import datetime
import os
import re
import sqlite3

from _luhuali_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                           DELETE_IDS, ROWS, BASELINE_TOTAL, EXPECTED_TOTAL)

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 16-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-14s | %-14s | %-20s | %s | %-9s | %-9s | %s' % (
        no, code, name, spec, model or 'NULL', base, aux,
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))

# ---- 2. 算术 / 结构自检 ---------------------------------------------------
non_null = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    m_unit = re.match(r'1支=(\d+(?:\.\d+)?)码$', aux)
    if not m_unit:
        fail('row %d aux_unit unparsable: %r' % (no, aux))
    ypp = float(m_unit.group(1))
    if stock is None:
        if auxq is not None:
            fail('row %d stock NULL but aux_quantity=%r' % (no, auxq))
        continue
    non_null += 1
    m = re.match(r'(?:(\d+(?:\.\d+)?)支)?(?:(\d+(?:\.\d+)?)码)?$', auxq or '')
    if not m or (m.group(1) is None and m.group(2) is None):
        fail('row %d aux_quantity unparsable: %r' % (no, auxq))
    calc = (float(m.group(1) or 0) * ypp) + float(m.group(2) or 0)
    if abs(calc - stock) > 1e-6:
        fail('row %d arithmetic mismatch: %s -> %g != %g (ypp=%g)'
             % (no, auxq, calc, stock, ypp))
print('ARITHMETIC: %d/%d non-null rows pass (stock = 支数 x ypp + 散码, ypp from aux_unit)'
      % (non_null, len(ROWS)))
if non_null != 15:
    fail('expected 15 non-null stock rows, got %d' % non_null)

codes = [r[1] for r in ROWS]
if codes != ['020323', '020301', '020302', '020303', '020304', '020324',
             '020309', '020310', '020311', '020316', '020317', '020318',
             '020319', '020320', '020321', '020322']:
    fail('image-order code sequence mismatch: %r' % codes)
if len(set(codes)) != 16 or any(not c.startswith('0203') for c in codes):
    fail('codes not unique / not in 0203 segment')
if [r[3] for r in ROWS] != ['足0.4面料黑', '足0.6面料黑', '足0.8面料黑', '足1.0面料黑',
                            '足1.2面料黑', '足1.4面料黑', '足0.6白色', '足0.8白色',
                            '足1.0白色', '足0.6-A级白色', '足0.8-A级白色', '足1.0-A级白色',
                            '足0.6-A级黑色', '足0.8-A级黑色', '足1.0-A级黑色', '足1.2-A级黑色']:
    fail('spec sequence mismatch')
if [r[4] for r in ROWS][1:4] != ['1.0-（蓝包）黑30y', '1.2-（蓝包）黑30y', '1.3-（蓝包）黑30y']:
    fail('full-width bracket model mismatch')
if len(DELETE_IDS) != 23 or len(set(DELETE_IDS)) != 23:
    fail('delete id list invalid')
if len(ROWS) != 16:
    fail('expected 16 rows')
print('STRUCTURE: 16 unique 0203xx codes in image order; 23 explicit delete ids; '
      'specs / full-width-bracket models exact; ypp 30 or 50 by aux_unit')

# ---- 3. WAL 在线备份 ------------------------------------------------------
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
    'cat28': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
print('BACKUP cat28 ids =', [r[0] for r in b.execute(
    'SELECT product_id FROM product WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,))])
b.close()
if BASE['integrity'] != 'ok' or BASE['cat28'] != 23:
    fail('backup baseline unexpected: %r' % (BASE,))
if BASE['total_p'] != BASELINE_TOTAL:
    fail('product baseline changed from %d: %d' % (BASELINE_TOTAL, BASE['total_p']))

# ---- 4. 备份内存副本演练 --------------------------------------------------
bak_src = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
mem = sqlite3.connect(':memory:')
bak_src.backup(mem)
bak_src.close()
mem.execute('PRAGMA foreign_keys = ON')
fk_on_err = ''
try:
    mem.execute('INSERT INTO product (product_code, product_name, category_id, status) VALUES (?,?,?,?)',
                ('_PROBE_', '_PROBE_', CATEGORY_ID, 1))
except sqlite3.Error as e:
    fk_on_err = str(e)
    mem.rollback()
print('REHEARSAL FK=ON INSERT error =', repr(fk_on_err))
if 'product_weight_categories' not in fk_on_err:
    fail('expected dangling-FK error did not appear; refusing to bypass FK blindly')
mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
ph = ','.join('?' * len(DELETE_IDS))
cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id=?' % ph,
            DELETE_IDS + [CATEGORY_ID])
INSERT_SQL = ('INSERT INTO product '
              '(product_code, product_name, category_id, specification, model, '
              ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
              ' stock_quantity, aux_quantity, preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)')


def values(r):
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)


for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat28': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect_reh = dict(BASE)
expect_reh['total_p'] = EXPECTED_TOTAL
expect_reh['cat28'] = 16
if reh != expect_reh:
    fail('rehearsal did not produce expected state: got %r expect %r' % (reh, expect_reh))
mem.close()
print('REHEARSAL PASSED')

# ---- 5. 生产库单事务「先删后插」------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')
print('LIVE connection foreign_keys =', con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    node = cur.execute('SELECT id, category_name, category_code, parent_id, level '
                       'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 3, 3):
        fail('category node 28 / 露华里 changed: %r' % (node,))
    live_ids = [r[0] for r in cur.execute(
        'SELECT product_id FROM product WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,))]
    if live_ids != sorted(DELETE_IDS):
        fail('delete id list drifted from precheck: live=%r expected=%r'
             % (live_ids, sorted(DELETE_IDS)))
    # 入向引用：voice_phrase_mapping.product_id ON DELETE CASCADE
    ref = cur.execute('SELECT COUNT(*) FROM voice_phrase_mapping WHERE product_id IN (%s)' % ph,
                      DELETE_IDS).fetchone()[0]
    print('voice_phrase_mapping refs to delete ids =', ref)
    if ref:
        fail('inbound FK references exist; refusing to delete (would CASCADE)')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if before != BASELINE_TOTAL:
        fail('live baseline drifted from backup: %d' % before)
    cur.execute('DELETE FROM product WHERE product_id IN (%s) AND category_id=?' % ph,
                DELETE_IDS + [CATEGORY_ID])
    deleted = cur.rowcount
    left = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if deleted != 23 or left != 0:
        con.rollback()
        fail('delete count incorrect (deleted=%d left=%d), rolled back' % (deleted, left))
    if cur.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0203%'").fetchone()[0]:
        con.rollback()
        fail('0203 segment not empty after delete, rolled back')
    inserted = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        inserted += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if inserted != 16 or n_cat != 16 or after != EXPECTED_TOTAL:
        con.rollback()
        fail('write count incorrect (inserted=%d cat28=%d total=%d), rolled back'
             % (inserted, n_cat, after))
    con.commit()
    print('DELETE affected =', deleted, '| INSERT affected =', inserted,
          '| product %d -> %d' % (before, after))
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()

# ---- 6. 逐字段读回 --------------------------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
got = v.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_code',
                (CATEGORY_ID,)).fetchall()
print('=== POST-REPLACE VERIFY ===')
print('product total =', v.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('cat28 rows =', len(got))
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
                        ('aux_quantity', auxq), ('category_id', CATEGORY_ID), ('status', 1)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    if stock is None:
        if g['stock_quantity'] is not None:
            mismatches.append((code, 'stock_quantity', g['stock_quantity'], None))
    elif g['stock_quantity'] is None or abs(g['stock_quantity'] - stock) > 1e-6:
        mismatches.append((code, 'stock_quantity', g['stock_quantity'], stock))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('all NULL columns (barcode/cost_price/conversion_rate/preset_price) =',
      all(all(x[f] is None for f in ('barcode', 'cost_price', 'conversion_rate', 'preset_price'))
          for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('--- read-back ---')
for x in got:
    print(' ', x['product_id'], x['product_code'], repr(x['product_name']),
          repr(x['specification']), 'model=', repr(x['model']), x['base_unit'],
          x['aux_unit'], x['stock_quantity'], repr(x['aux_quantity']), x['created_at'])
print('r02 model bytes =', [hex(ord(c)) for c in by_code['020301']['model']])
print('r10 spec bytes =', [hex(ord(c)) for c in by_code['020316']['specification']])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
