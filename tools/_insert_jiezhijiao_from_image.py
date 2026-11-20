# -*- coding: utf-8 -*-
"""把截图右侧 3 条商品插入已存在的「接枝胶」分类节点 (id=41 / code=0304)。

Source: clipboard-2026-11-15T08-54-28-920Z-29c1e043.png (1320x394)
识读：tools/_crop_jiezhijiao_image.py（2x/4x/8x 分块）
      + tools/_grid_jiezhijiao.py（水平网格线实测 34/35,54,73,92 -> 3 行 x 19px；
        垂直投影实测 191/272/433/590/707/802/903/1004/1127/1228/1289
        -> 11 列真实边界；无重叠拼接 6x/10x/16x + 单格 24x/30x/40x 特写）
      + K_bottom_12x 确认表格下方无第 4 行。

节点核对：库内 接枝胶 id=41 / code=0304 / parent=4(胶粘类) / level=3 /
sort=4 / status=1，无子节点、原 0 条商品（0304% 商品 0 行）。外部台账树
红旗+蓝底高亮的正是「接枝胶」，上邻 粉胶(库40/sort3)、下邻 白胶(库42/sort5)
逐项对齐 => 本次只插商品，不新建分类。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

按图原样保留：规格「多正285 13kg」在 285 与 13kg 之间有一个空格
（历史单据同时存在带空格「多正285 13kg」与不带空格「多正28513kg」两种写法，
按截图只录带空格版本，不擅自补别名）；型号「霸力4.5kg」（4.5 非 1.5）、
「牛皮12kg(多正)」括号按 30x/40x 特写判为半角英文括号且无额外空格；
第 2 行型号整格空白 -> NULL。3 行库存 = 辅助数量 x 1（辅助单位 1桶）。

安全链：只读预检 -> 清单+算术/结构断言 -> 零冲突/节点断言 -> WAL 在线备份
-> 内存副本演练（FK=ON 复现悬空外键 -> FK=OFF 成功）-> 单事务插入
-> 逐字段读回（含 model）-> 独立进程复核 + 下游命中率 + 探活。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 报 no such table；不改 schema。
"""
import datetime
import os
import re
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
CATEGORY_ID = 41
CATEGORY_NAME = '接枝胶'
CATEGORY_CODE = '0304'
NAME = '接枝胶'

# (row_no, code, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '030401', '霸力285',       '霸力4.5kg',      '桶', '1桶', 10,  '10桶'),
    (2, '030402', '巨轮285',       None,             '桶', '1桶', 19,  '19桶'),
    (3, '030403', '多正285 13kg',  '牛皮12kg(多正)', '桶', '1桶', 129, '129桶'),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 3-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-14s | %-16s | %-3s | %-5s | %s' % (
        no, code, spec, model or 'NULL', aux,
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))

# ---- 2. 算术 / 结构自检 ---------------------------------------------------
non_null = 0
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    if aux != '1' + base:
        fail('row %d aux_unit %s inconsistent with base_unit %s' % (no, aux, base))
    if stock is None:
        if auxq is not None:
            fail('row %d stock NULL but aux_quantity=%r' % (no, auxq))
        continue
    non_null += 1
    m = re.match(r'(\d+(?:\.\d+)?)' + re.escape(base) + r'$', auxq or '')
    if not m:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    if abs(float(m.group(1)) - stock) > 1e-6:
        fail('row %d stock mismatch: %s x 1 != %g' % (no, m.group(1), stock))
print('ARITHMETIC: %d non-null rows pass (stock = aux_qty x 1); %d rows both NULL'
      % (non_null, len(ROWS) - non_null))
if non_null != 3:
    fail('expected 3 non-null stock rows, got %d' % non_null)

codes = [r[1] for r in ROWS]
if codes != ['030401', '030402', '030403']:
    fail('codes must be 030401..030403 in image order, got %r' % codes)
if len(set(codes)) != 3:
    fail('duplicate codes')
if [r[2] for r in ROWS] != ['霸力285', '巨轮285', '多正285 13kg']:
    fail('spec sequence mismatch')
if [r[3] for r in ROWS] != ['霸力4.5kg', None, '牛皮12kg(多正)']:
    fail('model sequence mismatch (row2 must be NULL)')
if any(r[4] != '桶' or r[5] != '1桶' for r in ROWS):
    fail('unit columns unexpected')
print('STRUCTURE: 3 codes sequential; specs/models exact; row2 model NULL; '
      'base=桶 aux=1桶 for all rows')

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
    'cat41': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['cat41'] != 0:
    fail('backup baseline unexpected: %r' % (BASE,))
if BASE['total_p'] != 1457:
    fail('product baseline changed from 1457: %d' % BASE['total_p'])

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
print('REHEARSAL FK=ON error =', repr(fk_on_err))
if 'product_weight_categories' not in fk_on_err:
    fail('expected dangling-FK error did not appear; refusing to bypass FK blindly')
mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
INSERT_SQL = ('INSERT INTO product '
              '(product_code, product_name, category_id, specification, model, '
              ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
              ' stock_quantity, aux_quantity, preset_price, status) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)')


def values(r):
    no, code, spec, model, base, aux, stock, auxq = r
    return (code, NAME, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)


for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat41': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect_reh = dict(BASE)
expect_reh['total_p'] = BASE['total_p'] + 3
expect_reh['cat41'] = 3
if reh != expect_reh:
    fail('rehearsal did not produce expected state: got %r expect %r' % (reh, expect_reh))
mem.close()
print('REHEARSAL PASSED')

# ---- 5. 生产库单事务写入 --------------------------------------------------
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
        fail('category node 41 / 接枝胶 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != BASE['total_p'] or before_cat != 0:
        fail('live baseline drifted from backup (total=%d cat41=%d), refusing to write'
             % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 3 or n_cat != 3 or after != before + 3:
        con.rollback()
        fail('write count incorrect (affected=%d cat41=%d total=%d), rolled back'
             % (affected, n_cat, after))
    con.commit()
    print('INSERT affected =', affected, '| product %d -> %d' % (before, after))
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
print('=== POST-INSERT VERIFY ===')
print('product total =', v.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('cat41 rows =', len(got))
by_code = {x['product_code']: x for x in got}
mismatches = []
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    if code not in by_code:
        mismatches.append((code, 'MISSING', None, None))
        continue
    g = by_code[code]
    for field, want in (('product_name', NAME), ('specification', spec),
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
    print(' ', x['product_id'], x['product_code'], x['product_name'],
          repr(x['specification']), 'model=', repr(x['model']), x['base_unit'],
          x['aux_unit'], x['stock_quantity'], repr(x['aux_quantity']), x['created_at'])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
