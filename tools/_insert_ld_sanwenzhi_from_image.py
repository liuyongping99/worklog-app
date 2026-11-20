# -*- coding: utf-8 -*-
"""把截图右侧 6 条商品插入已存在的「LD特软三文治」分类节点 (id=87 / code=0706)。

Source: clipboard-2026-11-15T07-50-38-370Z-df876215.png
识读：tools/_crop_ld_sanwenzhi_image.py（2x/4x/8x/16x 分块）
      + tools/_grid_ld_sanwenzhi.py（水平网格线实测：表头底 y=35，
        数据行边界 35/54/73/92/111/130/149，共 6 行 x 19px；
        垂直线定出 11 列边界；无重叠拼接 10x/16x + 每格 24x 特写）
      + K_qty_1_3_16x / K_qty_4_6_16x 纠正小图串行错觉：
        库存 4819.5 属行2（不是行1）、17 属行5（不是行6），行1/行6 双 NULL。

节点核对：库内 LD特软三文治 id=87 / code=0706 / parent=8(特材类) / level=3 /
sort=6 / status=1，无子节点、原 0 条商品（0706% 商品 0 行）。外部台账树
红旗+蓝底高亮的正是「LD特软三文治」，上邻 QB特软(库86/sort5)、下邻
牛津布(库88/sort7) 逐项对齐 => 本次只插商品，不新建分类。
注意：另有 三文治(27, 辅料类) / 7P环保三文治(144) / 7P环保磅布三文治(145)
/ 磅布三文治子节点(169-171) 等多套同名主数据，与本次无关。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model(全 NULL), 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。
  品名按图原样写作「LD-特软三文治」（半角连字符），与分类节点名
  「LD特软三文治」不同；历史单据 + product_units(id=14) 也是带连字符的写法。
  规格分隔符用 ASCII '-' (0x2d)：历史单据 LD-特软三文治 的「黑色-0.6」
  经字节核对为 0x2d，同软件前批（LB特软 / 猪皮纹HA / 牛津布）亦然。

按图原样保留的异常：编号乱序 —— 行1=070601, 行2=070606, 行3=070602,
行4=070603, 行5=070604, 行6=070605（070606 提前出现在第2行，对应 0.6 规格）；
集合恰为 070601..070606 六码齐全。不擅自排序、不擅自改字。
规格厚度 0.4/0.6/0.8/1.0/1.2/1.4（比前批多 0.4）。
4 个非空行 库存 = 辅助数量 x 1；2 行 stock/aux_qty 双 NULL。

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
CATEGORY_ID = 87
CATEGORY_NAME = 'LD特软三文治'
CATEGORY_CODE = '0706'
NAME = 'LD-特软三文治'

# (row_no, code, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '070601', '黑色-0.4', None, '码', '1码', None,   None),
    (2, '070606', '黑色-0.6', None, '码', '1码', 4819.5, '4819.5码'),
    (3, '070602', '黑色-0.8', None, '码', '1码', 2167.5, '2167.5码'),
    (4, '070603', '黑色-1.0', None, '码', '1码', 3847.7, '3847.7码'),
    (5, '070604', '黑色-1.2', None, '码', '1码', 17,     '17码'),
    (6, '070605', '黑色-1.4', None, '码', '1码', None,   None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 6-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-10s | %-3s | %-10s | %s' % (
        no, code, spec, aux, ('NULL' if stock is None else '%g' % stock),
        auxq or 'NULL'))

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
if non_null != 4:
    fail('expected 4 non-null stock rows, got %d' % non_null)

# 编号集合断言（乱序按图原样，不排序）
codes = [r[1] for r in ROWS]
expected_set = {'0706%02d' % i for i in range(1, 7)}
if len(set(codes)) != 6 or set(codes) != expected_set:
    fail('codes must be exactly 070601..070606, got %r' % codes)
if codes != ['070601', '070606', '070602', '070603', '070604', '070605']:
    fail('code order changed from image (row2=070606), got %r' % codes)
print('CODES: 6 unique = 070601..070606; image order kept (row2=070606, no sorting)')
THICKS = ['0.4', '0.6', '0.8', '1.0', '1.2', '1.4']
if [r[2] for r in ROWS] != ['黑色-' + t for t in THICKS]:
    fail('spec thickness sequence mismatch')
if any(r[3] is not None for r in ROWS):
    fail('model column expected all NULL')
if any(r[4] != '码' or r[5] != '1码' for r in ROWS):
    fail('unit columns unexpected')
print('STRUCTURE: 6 specs 0.4..1.4 in image order; model all NULL; '
      'base=码 aux=1码 for all rows')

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
    'cat87': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
print('BACKUP integrity =', BASE['integrity'])
b.close()
if BASE['integrity'] != 'ok' or BASE['cat87'] != 0:
    fail('backup baseline unexpected: %r' % (BASE,))
if BASE['total_p'] != 1451:
    fail('product baseline changed from 1451: %d' % BASE['total_p'])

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
    'cat87': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect_reh = dict(BASE)
expect_reh['total_p'] = BASE['total_p'] + 6
expect_reh['cat87'] = 6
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
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 8, 3):
        fail('category node 87 / LD特软三文治 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != BASE['total_p'] or before_cat != 0:
        fail('live baseline drifted from backup (total=%d cat87=%d), refusing to write'
             % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 6 or n_cat != 6 or after != before + 6:
        con.rollback()
        fail('write count incorrect (affected=%d cat87=%d total=%d), rolled back'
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
print('cat87 rows =', len(got))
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
print('all NULL columns =', all(all(x[f] is None for f in
      ('barcode', 'cost_price', 'conversion_rate', 'preset_price', 'model')) for x in got))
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
