# -*- coding: utf-8 -*-
"""把截图右侧 36 条商品插入已存在的「猪皮纹HA」分类节点 (id=82 / code=0701)。

Source: clipboard-2026-11-14T10-21-28-203Z-a75014dd.png
识读：tools/_crop_zhupiwen_image.py（4x/8x/10x/12x 分块）
      + tools/_join_zhupiwen_cols.py（行号/编号/规格/库存/辅助数量拼接逐行核对
        + 边界行 8-12 / 14-18 二次确认），产物在 tools/_crops_20261114_zhupiwen/。

节点核对：库内 猪皮纹HA id=82 / code=0701 / parent=8(特材类) / level=3 /
sort=1 / status=1，无子节点、原 0 条商品（0701% 商品 0 行）。外部台账树里
红旗+蓝底高亮的正是「猪皮纹HA」，上下邻居 猪皮纹HC / LB鱼鳞布特软 与库内
83 / 84 逐项对齐 => 本次只插商品，不新建分类。
编号 070101..070136 = 分类码 0701 + 2 位序号，与库内「分类码+2位序号」规则
一致（同层 0707 牛津布），零冲突。

字段映射（沿用 2026-11-14 已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model(全 NULL), 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。
  规格分隔符用 ASCII '-' (0x2d)：历史单据 HA猪皮纹特软 的规格
  「黑色-0.6」「杏色014#-1.4」经字节核对为 0x2d，同软件前批（牛津布）
  亦用半角且下游 39/39 命中 —— 保持全库口径一致、保证回填命中。
  截图里 21-36 行的 057#/071#/070#/055# 前缀经 12x 特写确认「前面没有颜色
  汉字」，按图原样录入，不擅自补「杏色/米白」等。

自检：辅助单位 1码 -> 库存 = 辅助数量 x 1（非空行 25/25）；
8 组规格前缀 x 厚度序列 0.6/0.8/1.0/1.2/1.4 严格分组 + 编号连续
070101..070136 -> 排除串行。空库存行 stock/aux_qty 双 NULL。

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
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
CATEGORY_ID = 82
CATEGORY_NAME = '猪皮纹HA'
CATEGORY_CODE = '0701'
NAME = 'HA猪皮纹特软'

# (row_no, code, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '070101', '黑色-0.6',        None, '码', '1码', 2397,   '2397码'),
    (2,  '070102', '黑色-0.8',        None, '码', '1码', 1783.5, '1783.5码'),
    (3,  '070103', '黑色-1.0',        None, '码', '1码', 1223.5, '1223.5码'),
    (4,  '070104', '黑色-1.2',        None, '码', '1码', 2197,   '2197码'),
    (5,  '070105', '黑色-1.4',        None, '码', '1码', 2000.5, '2000.5码'),
    (6,  '070106', '红棕色059#-0.6',  None, '码', '1码', 2.5,    '2.5码'),
    (7,  '070107', '红棕色059#-0.8',  None, '码', '1码', 3,      '3码'),
    (8,  '070108', '红棕色059#-1.0',  None, '码', '1码', None,   None),
    (9,  '070109', '红棕色059#-1.2',  None, '码', '1码', 13.5,   '13.5码'),
    (10, '070110', '红棕色059#-1.4',  None, '码', '1码', 19.5,   '19.5码'),
    (11, '070111', '杏色014#-0.6',    None, '码', '1码', None,   None),
    (12, '070112', '杏色014#-0.8',    None, '码', '1码', 1.5,    '1.5码'),
    (13, '070113', '杏色014#-1.0',    None, '码', '1码', 10,     '10码'),
    (14, '070114', '杏色014#-1.2',    None, '码', '1码', 108,    '108码'),
    (15, '070115', '杏色014#-1.4',    None, '码', '1码', 182.5,  '182.5码'),
    (16, '070116', '米白060#-0.6',    None, '码', '1码', 1,      '1码'),
    (17, '070117', '米白060#-0.8',    None, '码', '1码', 0.5,    '0.5码'),
    (18, '070118', '米白060#-1.0',    None, '码', '1码', None,   None),
    (19, '070119', '米白060#-1.2',    None, '码', '1码', None,   None),
    (20, '070120', '米白060#-1.4',    None, '码', '1码', 51.5,   '51.5码'),
    (21, '070121', '057#-0.6',        None, '码', '1码', 3,      '3码'),
    (22, '070122', '057#-0.8',        None, '码', '1码', 5,      '5码'),
    (23, '070123', '057#-1.0',        None, '码', '1码', 8,      '8码'),
    (24, '070124', '057#-1.2',        None, '码', '1码', None,   None),
    (25, '070125', '057#-1.4',        None, '码', '1码', None,   None),
    (26, '070126', '071#-0.6',        None, '码', '1码', 25.5,   '25.5码'),
    (27, '070127', '071#-0.8',        None, '码', '1码', 29.5,   '29.5码'),
    (28, '070128', '071#-1.0',        None, '码', '1码', 147,    '147码'),
    (29, '070129', '071#-1.2',        None, '码', '1码', None,   None),
    (30, '070130', '071#-1.4',        None, '码', '1码', None,   None),
    (31, '070131', '070#-0.6',        None, '码', '1码', 41.5,   '41.5码'),
    (32, '070132', '070#-0.8',        None, '码', '1码', 5,      '5码'),
    (33, '070133', '070#-1.0',        None, '码', '1码', 0.5,    '0.5码'),
    (34, '070134', '070#-1.2',        None, '码', '1码', 2.5,    '2.5码'),
    (35, '070135', '070#-1.4',        None, '码', '1码', None,   None),
    (36, '070136', '055#-0.6',        None, '码', '1码', None,   None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 36-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-16s | %-3s | %-3s | %-9s | %s' % (
        no, code, spec, base, aux, ('NULL' if stock is None else '%g' % stock),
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
print('ARITHMETIC: %d/%d non-null rows pass (stock = aux_qty x 1); %d rows both NULL'
      % (non_null, non_null, len(ROWS) - non_null))

GROUPS = [('黑色', 1, 5), ('红棕色059#', 6, 10), ('杏色014#', 11, 15),
          ('米白060#', 16, 20), ('057#', 21, 25), ('071#', 26, 30),
          ('070#', 31, 35), ('055#', 36, 36)]
TH = ['0.6', '0.8', '1.0', '1.2', '1.4']
expected = []
for prefix, a, b in GROUPS:
    for i, t in enumerate(TH[:b - a + 1]):
        expected.append((a + i, '0701%02d' % (a + i), prefix + '-' + t))
actual = [(r[0], r[1], r[2]) for r in ROWS]
if actual != expected:
    for x, y in zip(actual, expected):
        if x != y:
            fail('spec/code sequence mismatch: got %r expected %r' % (x, y))
    fail('spec/code sequence length mismatch')
print('STRUCTURE: 8 prefix groups x thickness series pass; codes consecutive 070101..070136')
codes = [r[1] for r in ROWS]
if len(set(codes)) != 36 or not all(c.startswith(CATEGORY_CODE) for c in codes):
    fail('codes not 36 unique values prefixed with category code')
print('CODES: 36 unique 6-digit, all prefixed with category code', CATEGORY_CODE)
if any(r[3] is not None for r in ROWS):
    fail('model column expected all NULL')
print('MODEL: all 36 NULL')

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
print('BACKUP integrity =', b.execute('PRAGMA integrity_check').fetchone()[0],
      '| product =', b.execute('SELECT COUNT(*) FROM product').fetchone()[0],
      '| cat82 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0])
b.close()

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
    'cat82': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'total_p': 1367, 'cat82': 36, 'total_c': 206,
           'integrity': 'ok', 'fk_violations': 5}:
    fail('rehearsal did not produce expected state')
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
    node = cur.execute('SELECT id, category_name, category_code, parent_id, level FROM product_categories WHERE id=?',
                       (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 8, 3):
        fail('category node 82 / 猪皮纹HA changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != 1331 or before_cat != 0:
        fail('unexpected baseline total=%d cat82=%d' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 36 or n_cat != 36 or after != before + 36:
        con.rollback()
        fail('write count incorrect (affected=%d cat82=%d total=%d), rolled back'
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
print('cat82 rows =', len(got))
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
