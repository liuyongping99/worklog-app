# -*- coding: utf-8 -*-
"""把截图左侧 2 条商品插入已存在的「电油」分类节点 (id=43 / code=0306)。

Source: clipboard-2026-11-15T09-15-33-181Z-2e7766fd.png (1313x432)
识读：tools/_crop_dianyou_image.py + _zoom2_dianyou.py + _zoom3_dianyou.py
      （2x/6x/12x/16x/20x/24x/30x 分块；树节点 6x 确认红旗+蓝底高亮是「电油」）
表格实测：行1 y=25..44、行2 y=45..64，共 2 行；列名依次为
  行号 / 商品编号 / 商品全名 / 规格 / 型号 / 基本单位 / 基本条码 /
  辅助单位 / 库存数量 / 辅助数量 / 预设售价1

节点核对：库内 电油 id=43 / code=0306 / parent=4(胶粘类) / level=3 /
sort=6 / status=1，无子节点、原 0 条商品（0306% 商品 0 行）。外部台账树
红旗+蓝底高亮的正是「电油」，上邻 白胶(库42/sort5)、下邻 伟明(库44/sort7)
逐项对齐 => 本次只插商品，不新建分类。

字段映射（沿用已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空白单元格一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

按图原样保留（不擅自减字/加别名）：
  规格「120# 20kg」在 # 与 20kg 之间有一个半角空格（30x 特写判定，
  宽度约为数字半宽）；历史单据同时存在「120# 20kg」与「120#20kg」
  两种写法，按截图只录带空格版本。型号「6kg」/「20kg」小写 kg 照录；
  即便规格里已含 20kg，型号列仍独立保留，不合并、不去重。
  行1 库存 29 = 辅助数量 29桶 x 1（辅助单位 1桶）；行2 库存/辅助数量整格空白 -> NULL。
  两行预设售价均为 **** 脱敏 -> NULL。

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
CATEGORY_ID = 43
CATEGORY_NAME = '电油'
CATEGORY_CODE = '0306'
NAME = '电油'

# (row_no, code, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '030601', '120#',        '6kg',  '桶', '1桶', 29,   '29桶'),
    (2, '030602', '120# 20kg',  '20kg', '桶', '1桶', None, None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 2-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-12s | %-6s | %-3s | %-5s | %s | %s' % (
        no, code, spec, model, base, aux,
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
print('ARITHMETIC: %d non-null row pass (stock = aux_qty x 1); %d row both NULL'
      % (non_null, len(ROWS) - non_null))
if non_null != 1:
    fail('expected 1 non-null stock row, got %d' % non_null)

codes = [r[1] for r in ROWS]
if codes != ['030601', '030602']:
    fail('codes must be 030601..030602 in image order, got %r' % codes)
if len(set(codes)) != 2:
    fail('duplicate codes')
if [r[2] for r in ROWS] != ['120#', '120# 20kg']:
    fail('spec sequence mismatch (row2 must keep the half-width space)')
if [r[3] for r in ROWS] != ['6kg', '20kg']:
    fail('model sequence mismatch')
if any(r[4] != '桶' or r[5] != '1桶' for r in ROWS):
    fail('unit columns unexpected')
print('STRUCTURE: 2 codes sequential; specs/models exact; row2 stock+aux_qty NULL; '
      'base=桶 aux=1桶 for both rows')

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
    'cat43': b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                       (CATEGORY_ID,)).fetchone()[0],
    'total_c': b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': b.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(b.execute('PRAGMA foreign_key_check'))),
}
print('BACKUP BASE =', BASE)
b.close()
if BASE['integrity'] != 'ok' or BASE['cat43'] != 0:
    fail('backup baseline unexpected: %r' % (BASE,))
if BASE['total_p'] != 1460:
    fail('product baseline changed from 1460: %d' % BASE['total_p'])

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
    'cat43': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
expect_reh = dict(BASE)
expect_reh['total_p'] = BASE['total_p'] + 2
expect_reh['cat43'] = 2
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
        fail('category node 43 / 电油 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != BASE['total_p'] or before_cat != 0:
        fail('live baseline drifted from backup (total=%d cat43=%d), refusing to write'
             % (before, before_cat))
    affected = 0
    for r in ROWS:
        cur.execute(INSERT_SQL, values(r))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 2 or n_cat != 2 or after != before + 2:
        con.rollback()
        fail('write count incorrect (affected=%d cat43=%d total=%d), rolled back'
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
print('cat43 rows =', len(got))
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
print('row2 spec bytes =', [hex(ord(c)) for c in
                           v.execute("SELECT specification FROM product WHERE product_code='030602'").fetchone()[0]])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
