# -*- coding: utf-8 -*-
"""把截图右侧 17 条商品插入已存在的「万能胶」分类节点 (id=39 / code=0302)。

Source: clipboard-2026-11-14T10-40-57-082Z-ade05087.png
识读：tools/_crop_wannengjiao_image.py（4x/8x 分块）
      + tools/_join_wannengjiao_cols.py（整列 12x/16x + 无重叠拼接 + 单格 24x）
      + tools/_final_zoom_wannengjiao.py（绝对像素单行 24x 特写）
产物 tools/_crops_20261114_wannengjiao/。

节点核对：库内 万能胶 id=39 / code=0302 / parent=4(胶粘类) / level=3 /
sort=2 / status=1，无子节点、原 0 条商品（0302% 商品 0 行）。外部台账树里
红旗+蓝底高亮的正是「万能胶」，上下邻居 喷胶(库38/sort1) / 粉胶(库40/sort3)
逐项对齐 => 本次只插商品，不新建分类。编号 030201..030217 = 分类码 0302
+ 2 位序号，与同层 0301 喷胶 / 0303 粉胶 规则一致，零冲突。

字段映射（沿用 2026-11-14 已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。
  品名/规格中的空格按半角空格录入（截图 16x 可见明显字间距）；
  型号里的字母 480s / 919F / 806H3 / 800F3 / 400W 按图原样，不擅自"修正"为数字。

截图两处异常，按图原样录入并在交付说明里标为待确认：
  * 第 6 行品名是「多正 单边胶」（边），而第 5、7 行是「多正 单面胶」（面）
    —— 24x 并排特写字形确实不同，按图原样；
  * 第 15 行 基本单位 / 辅助单位 / 库存 / 辅助数量 四列全空白 -> 全部 NULL，
    其余 16 行都是「桶」/「1桶」。

自检：辅助单位 1桶 -> 库存 = 辅助数量 x 1（非空行 4/4）；
编号连续 030201..030217 + 型号非空 10 行 + 空库存 13 行 -> 排除串行。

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
CATEGORY_ID = 39
CATEGORY_NAME = '万能胶'
CATEGORY_CODE = '0302'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '030201', '万能胶309',       '祺瑞15kg',       '祺瑞14kg 绿色桶', '桶',  '1桶',  34,   '34桶'),
    (2,  '030202', '多正万能胶',      '309A 15kg',      '多正 14kg',       '桶',  '1桶',  658,  '658桶'),
    (3,  '030203', '巨轮万能胶',      '309A 15kg',      '巨轮309A 15kg',   '桶',  '1桶',  None, None),
    (4,  '030204', '霸力万能胶',      '309A',           None,              '桶',  '1桶',  None, None),
    (5,  '030205', '多正 单面胶',     '8063 13kg',      '13kg 单面胶',     '桶',  '1桶',  22,   '22桶'),
    (6,  '030206', '多正 单边胶',     '806H3 13kg',     '13kg 单面胶',     '桶',  '1桶',  None, None),
    (7,  '030207', '多正 单面胶',     '8063 3kg',       '3kg 单面胶',      '桶',  '1桶',  None, None),
    (8,  '030208', '多正',           '800F3 3kg',      None,              '桶',  '1桶',  None, None),
    (9,  '030209', '巨轮 单面胶',     '8063 13kg',      None,              '桶',  '1桶',  None, None),
    (10, '030210', '巨轮 单面胶',     '8063 9kg',       None,              '桶',  '1桶',  None, None),
    (11, '030211', '一哥万能胶',      '309 4kg',        None,              '桶',  '1桶',  None, None),
    (12, '030212', '向日葵万能胶',    '309 7.5kg',      None,              '桶',  '1桶',  None, None),
    (13, '030213', '白色万能胶',      '480 11kg',       '480s 净重10kg',   '桶',  '1桶',  None, None),
    (14, '030214', '一兴 单面胶',     '808 14.5kg',     '净重13.5kg',      '桶',  '1桶',  None, None),
    (15, '030215', '向日葵白色万能胶', '强力胶919F 16kg', '净重15kg',       None,  None,   None, None),
    (16, '030216', '多正万能胶',      '13kg',           '净重15kg',        '桶',  '1桶',  1,    '1桶'),
    (17, '030217', '南光万能胶',      '400W 16kg',      None,              '桶',  '1桶',  None, None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 17-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-18s | %-16s | %-18s | %-4s | %-4s | %-6s | %s' % (
        no, code, name, spec, model or '-', base or 'NULL', aux or 'NULL',
        ('NULL' if stock is None else '%g' % stock), auxq or 'NULL'))

# ---- 2. 算术 / 结构自检 ---------------------------------------------------
non_null = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if base is None:
        if aux is not None or stock is not None or auxq is not None:
            fail('row %d unit NULL but other columns not NULL' % no)
        continue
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
print('ARITHMETIC: %d/%d non-null rows pass (stock = aux_qty x 1); unit-NULL row 15 OK'
      % (non_null, non_null))
codes = [r[1] for r in ROWS]
if codes != ['0302%02d' % i for i in range(1, 18)] or len(set(codes)) != 17:
    fail('codes not consecutive/unique 030201..030217')
if not all(c.startswith(CATEGORY_CODE) for c in codes):
    fail('codes not prefixed with category code')
if sum(1 for r in ROWS if r[4] is not None) != 10:
    fail('expected exactly 10 non-null model rows')
if sum(1 for r in ROWS if r[7] is None) != 13:
    fail('expected exactly 13 NULL-stock rows')
print('STRUCTURE: codes consecutive, 10 non-null models, 13 NULL-stock rows')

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
      '| cat39 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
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
    'cat39': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'total_p': 1384, 'cat39': 17, 'total_c': 206,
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
        fail('category node 39 / 万能胶 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != 1367 or before_cat != 0:
        fail('unexpected baseline total=%d cat39=%d' % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 17 or n_cat != 17 or after != before + 17:
        con.rollback()
        fail('write count incorrect (affected=%d cat39=%d total=%d), rolled back'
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
print('cat39 rows =', len(got))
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
