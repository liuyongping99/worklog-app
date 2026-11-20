# -*- coding: utf-8 -*-
"""把截图右侧 23 条商品插入已存在的「封箱胶」分类节点 (id=48 / code=0312)。

Source: clipboard-2026-11-14T11-08-57-827Z-3be8f730.png
识读：tools/_crop_fengxiangjiao_image.py（4x/8x 分块）
      + tools/_join_fengxiangjiao_cols.py（无重叠列拼接 10x/12x/14x）
      + tools/_zoom2_fengxiangjiao.py（放宽列 16x + 单格 24x/40x）
产物 tools/_crops_20261114_fengxiangjiao/。

节点核对：库内 封箱胶 id=48 / code=0312 / parent=4(胶粘类) / level=3 /
sort=11 / status=1，无子节点、原 0 条商品（0312% 商品 0 行）。外部台账树里
红旗+蓝底高亮的正是「封箱胶」，上下邻居 双面胶(库47/sort10) /
文具胶(库49/sort12) 逐项对齐 => 本次只插商品，不新建分类。编号
031201..031223 = 分类码 0312 + 2 位序号，零冲突。

字段映射（沿用 2026-11-14 已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

本批特有：辅助单位出现换算率写法「1件=60卷」（行 2/10/19），
按图原样存入 aux_unit 完整字符串，不拆到 conversion_rate（图片无该列，
且与前几批一致）。算术自检按 aux_unit 分流：
  1件 / 1卷 -> rate 1；1件=60卷 -> rate 60（且允许额外「N卷」）。
  stock = 件数 x rate + 卷数。

字形按放大图原样，不擅自"修正"：
  * 规格括号半角 (黄)/(蓝)；分隔符星号 *；
  * 行 8 规格/型号是 24*72r（不是 22r）；行 9 型号 100y（不是 110y）；
  * 型号里行 9/10 用小写 mm，行 11-15 用大写 MM；行 15/20 末尾中文「米」；
  * 行 13 型号末尾 *120 后无单位；行 17 规格 RANDA ACC.（40x 首字母为 R）；
  * 行 21 型号「土黄色*70m」缺宽度数字；行 23 型号空。
  以上歧义项在交付说明里标注待确认。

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
CATEGORY_ID = 48
CATEGORY_NAME = '封箱胶'
CATEGORY_CODE = '0312'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '031201', '封箱胶',     '(黄)55*30r',       '(黄)55m*120m*30r',   '卷', '1件',       None, None),
    (2,  '031202', '封箱胶',     '(蓝)55*60r',       '(蓝)55m*70m*60r',    '卷', '1件=60卷',  60,   '1件'),
    (3,  '031203', '封箱胶',     '60*40r',           '60*40r*90y',         '件', '1件',       3,    '3件'),
    (4,  '031204', '封箱胶',     '55mm*30r',         '52.5*30r*125y',      '件', '1件',       8,    '8件'),
    (5,  '031205', '封箱胶',     '70*48r',           '70*48r*50y',         '件', '1件',       None, None),
    (6,  '031206', '封箱胶',     '72*24r',           '72*24r*100y',        '件', '1件',       None, None),
    (7,  '031207', '封箱胶',     '45*36r',           '43.5*36r*140m',      '件', '1件',       5,    '5件'),
    (8,  '031208', '封箱胶',     '24*72r',           '24*72r*75y',         '件', '1件',       None, None),
    (9,  '031209', '封箱胶',     '红色55mm',         '红色55mm*100y*30r',  '件', '1件',       1,    '1件'),
    (10, '031210', '封箱胶',     '绿色55mm',         '绿色55mm*70m*60r',   '卷', '1件=60卷',  61,   '1件1卷'),
    (11, '031211', '封箱胶',     '棕色70mm',         '棕色70MM*48卷*70米', '卷', '1卷',       None, None),
    (12, '031212', '封箱胶',     '蓝色70mm',         '蓝色70MM*48卷*70米', '卷', '1卷',       None, None),
    (13, '031213', '封箱胶',     '土黄色55mm',       '土黄色55MM*30卷*120', '卷', '1卷',       None, None),
    (14, '031214', '封箱胶',     '茶色60mm',         '茶色60MM*45卷*70米', '卷', '1卷',       None, None),
    (15, '031215', '封箱胶',     '白色55mm',         '白色55MM*70米',      '卷', '1卷',       60,   '60卷'),
    (16, '031216', '印刷封箱胶', '白底红字QSP',      '白底红字QSP',        '卷', '1卷',       None, None),
    (17, '031217', '印刷封箱胶', 'RANDA ACC.',       '50mm*200y',          '卷', '1卷',       None, None),
    (18, '031218', '封箱胶',     '透明50mm*足200y',  '30r/箱',             '卷', '1卷',       None, None),
    (19, '031219', '封箱胶',     '橙色55mm',         '橙色55mm*70m*60r',   '卷', '1件=60卷',  60,   '1件'),
    (20, '031220', '封箱胶',     '白色74mm',         '白色74mm*70米',      '卷', '1卷',       None, None),
    (21, '031221', '封箱胶',     '土黄色70mm',       '土黄色*70m',         '卷', '1卷',       None, None),
    (22, '031222', '封箱胶',     '绿色45mm',         '绿色45mm*70m*120r',  '卷', '1卷',       None, None),
    (23, '031223', '封箱胶',     '玫红色45mm',       None,                '卷', '1卷',       None, None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 23-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-10s | %-16s | %-22s | %-3s | %-9s | %-5s | %s' % (
        no, code, name, spec, model or '-', base or 'NULL', aux or 'NULL',
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))

# ---- 2. 算术 / 结构自检 ---------------------------------------------------
RATE = {'1件': 1, '1卷': 1, '1件=60卷': 60}
non_null = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if aux not in RATE:
        fail('row %d unknown aux_unit %r' % (no, aux))
    if stock is None:
        if auxq is not None:
            fail('row %d stock NULL but aux_quantity=%r' % (no, auxq))
        continue
    non_null += 1
    m = re.match(r'(?:(\d+)件)?(?:(\d+)卷)?$', auxq or '')
    if not m or not (m.group(1) or m.group(2)):
        fail('row %d aux_quantity unparsable: %r' % (no, auxq))
    pieces, rolls = int(m.group(1) or 0), int(m.group(2) or 0)
    calc = pieces * RATE[aux] + rolls
    if calc != stock:
        fail('row %d stock mismatch: %d件 x %d + %d卷 = %d != %g'
             % (no, pieces, RATE[aux], rolls, calc, stock))
print('ARITHMETIC: %d/%d non-null rows pass (stock = 件数 x rate + 卷数); '
      '15 NULL-stock rows OK' % (non_null, non_null))
codes = [r[1] for r in ROWS]
if codes != ['0312%02d' % i for i in range(1, 24)] or len(set(codes)) != 23:
    fail('codes not consecutive/unique 031201..031223')
if not all(c.startswith(CATEGORY_CODE) for c in codes):
    fail('codes not prefixed with category code')
if sum(1 for r in ROWS if r[4] is not None) != 22:
    fail('expected exactly 22 non-null model rows')
if sum(1 for r in ROWS if r[7] is None) != 15:
    fail('expected exactly 15 NULL-stock rows')
if sum(1 for r in ROWS if r[6] == '1件=60卷') != 3:
    fail('expected exactly 3 conversion-rate aux units')
if sum(1 for r in ROWS if r[5] == '卷') != 16 or sum(1 for r in ROWS if r[5] == '件') != 7:
    fail('base_unit distribution unexpected (expect 16 卷 / 7 件)')
if sum(1 for r in ROWS if r[2] == '印刷封箱胶') != 2:
    fail('expected exactly 2 印刷封箱胶 rows')
print('STRUCTURE: codes consecutive, 22 models, 8 non-null stocks, '
      '3 conversion aux units, 16卷/7件, 2 印刷封箱胶')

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
      '| cat48 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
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
    no, code, name, spec, model, base, aux, stock, auxq = r
    return (code, name, CATEGORY_ID, spec, model, None, None,
            base, aux, None, stock, auxq, None, 1)


for r in ROWS:
    cur.execute(INSERT_SQL, values(r))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat48': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'total_p': 1407, 'cat48': 23, 'total_c': 206,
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
    if node != (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, 4, 3):
        fail('category node 48 / 封箱胶 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != 1384 or before_cat != 0:
        fail('unexpected baseline total=%d cat48=%d' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 23 or n_cat != 23 or after != before + 23:
        con.rollback()
        fail('write count incorrect (affected=%d cat48=%d total=%d), rolled back'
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
print('cat48 rows =', len(got))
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
print('price/barcode/cost/conversion all NULL =', all(all(x[f] is None for f in
      ('barcode', 'cost_price', 'conversion_rate', 'preset_price')) for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('--- read-back ---')
for x in got:
    print(' ', x['product_id'], x['product_code'], x['product_name'],
          repr(x['specification']), 'model=', repr(x['model']),
          x['base_unit'], x['aux_unit'], x['stock_quantity'],
          repr(x['aux_quantity']), x['created_at'])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
