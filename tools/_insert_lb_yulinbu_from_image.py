# -*- coding: utf-8 -*-
"""把截图右侧 35 条商品插入已存在的「LB鱼鳞布特软」分类节点 (id=84 / code=0703)。

Source: clipboard-2026-11-15T07-13-02-906Z-59011366.png
识读：tools/_crop_lb_yulinbu_image.py（2x/8x 分块）
      + tools/_grid_lb_yulinbu.py（网格线实测：水平线 37 起每 19px 一条到 702，
        共 35 行；垂直线定出各列边界；「行号|编号|规格|库存|辅助数量」五列
        无重叠拼接 8x 逐行核对，纠正小图里 22/23、28/29 的数量错位）
      + tools/_zoom2_lb_yulinbu.py（型号列全空 / 品名全 LB特软 /
        行31-32 规格 24x / 底边无第36行）

节点核对：库内 LB鱼鳞布特软 id=84 / code=0703 / parent=8(特材类) / level=3 /
sort=3 / status=1，无子节点、原 0 条商品（0703% 商品 0 行）。外部台账树
红旗+蓝底高亮的正是「LB鱼鳞布特软」，上邻 猪皮纹HC(库83)、下邻
LC鱼鳞布特软(库85) 逐项对齐 => 本次只插商品，不新建分类。
编号 070301..070335 = 分类码 0703 + 2 位序号，零冲突。
注意：另有 7P环保LB鱼鳞布(149) 节点，属辅料类/7PPVC人造革，是另一套主数据，
      与本次无关，不要混淆。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model(全 NULL), 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。
  规格分隔符用 ASCII '-' (0x2d)：历史单据 LB特软 的「黑色-0.6」「070#-1.4」
  经字节核对为 0x2d，同软件前批（猪皮纹HA / 牛津布）亦然 -> 保证回填命中。

按图原样保留的异常：第 7 组 059# 的厚度顺序是 1.0/0.6/0.8/1.2/1.4
（1.0 提前），不是标准序列；不擅自排序、不擅自改字。
22 个非空行库存 = 辅助数量 x 1；13 行 stock/aux_qty 双 NULL。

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
CATEGORY_ID = 84
CATEGORY_NAME = 'LB鱼鳞布特软'
CATEGORY_CODE = '0703'
NAME = 'LB特软'

# (row_no, code, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '070301', '黑色-0.6',      None, '码', '1码', 3403,   '3403码'),
    (2,  '070302', '黑色-0.8',      None, '码', '1码', 2075,   '2075码'),
    (3,  '070303', '黑色-1.0',      None, '码', '1码', 5274.5, '5274.5码'),
    (4,  '070304', '黑色-1.2',      None, '码', '1码', 1305.5, '1305.5码'),
    (5,  '070305', '黑色-1.4',      None, '码', '1码', 18.5,   '18.5码'),
    (6,  '070306', '米白060#-0.6',  None, '码', '1码', None,   None),
    (7,  '070307', '米白060#-0.8',  None, '码', '1码', 8.5,    '8.5码'),
    (8,  '070308', '米白060#-1.0',  None, '码', '1码', None,   None),
    (9,  '070309', '米白060#-1.2',  None, '码', '1码', 13.5,   '13.5码'),
    (10, '070310', '米白060#-1.4',  None, '码', '1码', 37,     '37码'),
    (11, '070311', '杏色014#-0.6',  None, '码', '1码', 23,     '23码'),
    (12, '070312', '杏色014#-0.8',  None, '码', '1码', 6,      '6码'),
    (13, '070313', '杏色014#-1.0',  None, '码', '1码', 2,      '2码'),
    (14, '070314', '杏色014#-1.2',  None, '码', '1码', None,   None),
    (15, '070315', '杏色014#-1.4',  None, '码', '1码', None,   None),
    (16, '070316', '酒红022#-0.6',  None, '码', '1码', 32,     '32码'),
    (17, '070317', '酒红022#-0.8',  None, '码', '1码', 31,     '31码'),
    (18, '070318', '酒红022#-1.0',  None, '码', '1码', 6.5,    '6.5码'),
    (19, '070319', '酒红022#-1.2',  None, '码', '1码', 34.5,   '34.5码'),
    (20, '070320', '酒红022#-1.4',  None, '码', '1码', 14.5,   '14.5码'),
    (21, '070321', '071#-0.6',      None, '码', '1码', None,   None),
    (22, '070322', '071#-0.8',      None, '码', '1码', None,   None),
    (23, '070323', '071#-1.0',      None, '码', '1码', 25,     '25码'),
    (24, '070324', '071#-1.2',      None, '码', '1码', 16.5,   '16.5码'),
    (25, '070325', '071#-1.4',      None, '码', '1码', None,   None),
    (26, '070326', '070#-0.6',      None, '码', '1码', None,   None),
    (27, '070327', '070#-0.8',      None, '码', '1码', 22.5,   '22.5码'),
    (28, '070328', '070#-1.0',      None, '码', '1码', 46,     '46码'),
    (29, '070329', '070#-1.2',      None, '码', '1码', 18.5,   '18.5码'),
    (30, '070330', '070#-1.4',      None, '码', '1码', 2,      '2码'),
    # 按图原样：059# 组 1.0 提前，不排序
    (31, '070331', '059#-1.0',      None, '码', '1码', None,   None),
    (32, '070332', '059#-0.6',      None, '码', '1码', None,   None),
    (33, '070333', '059#-0.8',      None, '码', '1码', None,   None),
    (34, '070334', '059#-1.2',      None, '码', '1码', None,   None),
    (35, '070335', '059#-1.4',      None, '码', '1码', None,   None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 35-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-15s | %-3s | %-8s | %s' % (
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
if non_null != 22:
    fail('expected 22 non-null stock rows, got %d' % non_null)

STD = ['0.6', '0.8', '1.0', '1.2', '1.4']
GROUPS = [('黑色', 1, STD), ('米白060#', 6, STD), ('杏色014#', 11, STD),
          ('酒红022#', 16, STD), ('071#', 21, STD), ('070#', 26, STD),
          ('059#', 31, ['1.0', '0.6', '0.8', '1.2', '1.4'])]
expected = []
for prefix, start, thicks in GROUPS:
    for i, t in enumerate(thicks):
        n = start + i
        expected.append((n, '0703%02d' % n, prefix + '-' + t))
actual = [(r[0], r[1], r[2]) for r in ROWS]
if actual != expected:
    for x, y in zip(actual, expected):
        if x != y:
            fail('spec/code sequence mismatch: got %r expected %r' % (x, y))
    fail('spec/code sequence length mismatch')
print('STRUCTURE: 7 prefix groups x thickness series pass; 059# group keeps '
      'image order 1.0/0.6/0.8/1.2/1.4; codes consecutive 070301..070335')
codes = [r[1] for r in ROWS]
if len(set(codes)) != 35 or not all(c.startswith(CATEGORY_CODE) for c in codes):
    fail('codes not 35 unique values prefixed with category code')
print('CODES: 35 unique 6-digit, all prefixed with category code', CATEGORY_CODE)
if any(r[3] is not None for r in ROWS):
    fail('model column expected all NULL')
print('MODEL: all 35 NULL')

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
      '| cat84 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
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
    'cat84': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'total_p': 1451, 'cat84': 35, 'total_c': 206,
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
    node = cur.execute('SELECT id, category_name, category_code, parent_id, level '
                       'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 8, 3):
        fail('category node 84 / LB鱼鳞布特软 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != 1416 or before_cat != 0:
        fail('unexpected baseline total=%d cat84=%d' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 35 or n_cat != 35 or after != before + 35:
        con.rollback()
        fail('write count incorrect (affected=%d cat84=%d total=%d), rolled back'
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
print('cat84 rows =', len(got))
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
