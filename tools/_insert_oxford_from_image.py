# -*- coding: utf-8 -*-
"""把截图右侧 8 条商品插入已存在的「牛津布」分类节点 (id=88 / code=0707)。

Source: clipboard-2026-11-14T10-13-32-997Z-3b15c382.png
识读：tools/_crop_oxford_image.py 4x/8x/10x/12x 分块，tools/_crops_20261114_oxford/。

节点核对：库内 牛津布 id=88 / code=0707 / parent=8(特材类) / level=3 / sort=7 /
status=1，无子节点、原 0 条商品。外部台账树里红旗高亮的正是「牛津布」，
夹在 LD特软三文治(库 87/sort6) 与 GA(库 89/sort8) 之间 —— 两边分类树完全对齐。
=> 本次只插商品，不新建分类。编号 070701..070708 = 分类码 0707 + 2 位序号，
   与库内「分类码+2位序号」规则一致，零冲突（0707% 原有 0 行）。

识读纠正（小图误读 -> 放大后确认）：
  品名是「牛津布底纯胶」，不是「牛津布起绒胶」；
  规格黑色组 0.6-黑色 / 0.8-黑色 / 1.0-黑色 / 1.2-黑色（半角连字符，
  与历史单据 32 行写法完全一致）；白色组 0.6/0.8/1.0/1.2 (白色)；
  型号列 8 行全空 -> NULL；库存与辅助数量两列逐位一致
  （57.5/57.5码、35.5/35.5码、8.5/8.5码，不是小图误看的 36.6/36.5）。

字段映射（沿用 2026-11-14 已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model(全 NULL), 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空格/脱敏一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。
  括号按同系统既有口径用半角 (白色)（前一批「其它类」的 (机打)/(手打)
  也是半角；历史单据里该品名没有白色规格，故不影响任何现有回填）。

自检：辅助单位 1码 换算率 1 -> 库存 = 辅助数量 × 1（8/8）；
黑白两组规格数字严格对称 0.6/0.8/1.0/1.2 且编号连续 070701..08 -> 排除串行。

安全链：只读预检 -> 清单+算术断言 -> 零冲突/节点断言 -> WAL 在线备份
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
CATEGORY_ID = 88
CATEGORY_NAME = '牛津布'
CATEGORY_CODE = '0707'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '070701', '牛津布底纯胶', '0.6-黑色',  None, '码', '1码', 1994,   '1994码'),
    (2, '070702', '牛津布底纯胶', '0.8-黑色',  None, '码', '1码', 2380.5, '2380.5码'),
    (3, '070703', '牛津布底纯胶', '1.0-黑色',  None, '码', '1码', 2635.5, '2635.5码'),
    (4, '070704', '牛津布底纯胶', '1.2-黑色',  None, '码', '1码', 997,    '997码'),
    (5, '070705', '牛津布底纯胶', '0.6(白色)', None, '码', '1码', 57.5,   '57.5码'),
    (6, '070706', '牛津布底纯胶', '0.8(白色)', None, '码', '1码', 34,     '34码'),
    (7, '070707', '牛津布底纯胶', '1.0(白色)', None, '码', '1码', 35.5,   '35.5码'),
    (8, '070708', '牛津布底纯胶', '1.2(白色)', None, '码', '1码', 8.5,    '8.5码'),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 8-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-12s | %-12s | model=%-5s | %-3s | %-3s | %-7s | %s' % (
        no, code, name, spec, model or '-', base, aux, '%g' % stock, auxq))

# ---- 2. 算术 / 结构自检 ---------------------------------------------------
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    m = re.match(r'1(.+)$', aux)
    if not m or m.group(1) != base:
        fail('row %d aux_unit %s inconsistent with base_unit %s' % (no, aux, base))
    q = re.match(r'(\d+(?:\.\d+)?)' + re.escape(base) + r'$', auxq)
    if not q:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    if abs(float(q.group(1)) - stock) > 1e-6:
        fail('row %d stock mismatch: %s x 1 != %g' % (no, q.group(1), stock))
print('ARITHMETIC: 8/8 rows pass (stock = aux_qty x 1)')

# 黑白两组规格数字对称 + 编号连续，排除串行
nums = [r[3].split('-')[0].split('(')[0] for r in ROWS]
if nums[:4] != nums[4:] or nums[:4] != ['0.6', '0.8', '1.0', '1.2']:
    fail('spec thickness sequence not symmetric: %s' % nums)
codes = [r[1] for r in ROWS]
if codes != ['07070%d' % i for i in range(1, 9)]:
    fail('codes are not consecutive 070701..070708')
print('STRUCTURE: black/white spec groups symmetric, codes consecutive')
if len(set(codes)) != 8 or not all(c.startswith(CATEGORY_CODE) for c in codes):
    fail('codes not 8 unique values prefixed with category code')
print('CODES: 8 unique 6-digit, all prefixed with category code', CATEGORY_CODE)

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
      '| cat88 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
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
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    cur.execute('INSERT INTO product '
                '(product_code, product_name, category_id, specification, model, '
                ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
                ' stock_quantity, aux_quantity, preset_price, status) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (code, name, CATEGORY_ID, spec, model, None, None,
                 base, aux, None, stock, auxq, None, 1))
mem.commit()
reh = {
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'cat88': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'total_p': 1331, 'cat88': 8, 'total_c': 206,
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
        fail('category node 88 / 牛津布 changed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph, codes).fetchone()[0]:
        fail('target product codes already exist')
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    if before != 1323 or before_cat != 0:
        fail('unexpected baseline total=%d cat88=%d' % (before, before_cat))
    affected = 0
    for r in ROWS:
        no, code, name, spec, model, base, aux, stock, auxq = r
        cur.execute('INSERT INTO product '
                    '(product_code, product_name, category_id, specification, model, '
                    ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
                    ' stock_quantity, aux_quantity, preset_price, status) '
                    'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (code, name, CATEGORY_ID, spec, model, None, None,
                     base, aux, None, stock, auxq, None, 1))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 8 or n_cat != 8 or after != before + 8:
        con.rollback()
        fail('write count incorrect (affected=%d cat88=%d total=%d), rolled back'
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
print('cat88 rows =', len(got))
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
    if abs((g['stock_quantity'] or 0) - stock) > 1e-6:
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
