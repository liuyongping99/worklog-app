# -*- coding: utf-8 -*-
"""在「回力胶(30)」下新建子分类「C料80度」并导入截图右侧 5 条商品。

Source: clipboard-2026-11-14T10-04-56-823Z-975222e3.png
识读：tools/_crop_c80_image.py 分块放大（4x/8x/10x），tools/_crops_20261114_c80/。
关键纠正：商品编号是 02051401..02051405（不是小图误读的 020614xx）；
品名 C黑回力胶80度；规格末尾 110y / 55y，型号末尾 100m / 50m；
行4 规格是 1.4m*0.6*110y（不是 0.5）。

分类编码依据（三路交叉验证，非猜）：
  1) 回力胶 id=30 / code=0205 / level=3 / parent=3（辅料类）；
     13 个子节点 level=4，code = 0205 + 2 位序号，现最大 020513，sort 最大 13。
  2) 同层商品编号规则：分类 code(6位) + 2位序号(8位)，
     例 分类 125/020501 -> 商品 02050101..02050131；其它子节点同理。
  3) 截图 5 条商品编号 02051401..02051405 的前缀正是 020514。
  => 新节点 code=020514, parent_id=30, level=4, sort_order=14, status=1。
  外部台账树里 C料80度 排在「定做」之后（最后一位），与 sort=14 一致。
  库内不存在同名 / 同码节点（预检已确认）。

商品字段映射（沿用 2026-11-14 已拍板口径）：
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1 **** 脱敏 -> preset_price NULL；空格/脱敏一律 NULL。
  cost_price / conversion_rate / preset_price / barcode 一律 NULL；status=1。

两层算术自检：
  A) 辅助单位 1码，换算率 1 -> 库存 = 辅助数量数字 × 1（5 行全过）。
  B) 规格末尾码数 / 型号末尾米数 = 1.1（110y/100m、55y/50m），
     且规格与型号前两段尺寸完全一致 -> 排除串行 / 数字看错。

安全链：只读预检 -> 清单+算术断言 -> 编码零冲突断言 -> WAL 在线备份
-> 备份内存副本演练（FK=ON 复现悬空外键报错 -> FK=OFF 成功）
-> 单事务（先插分类拿 id，再插 5 条商品，双表要么全成要么全滚）
-> 逐字段读回（含 model）-> 独立进程复核 + 探活。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories（models/_init.py:1084-1088），FK=ON 下 INSERT product
会报 no such table。product_categories 自身 FK(parent_id) 目标表正常，
但同一事务里仍需统一连接；事务内显式断言 parent id=30 存在。
时间戳：两个表都不显式指定 created_at/updated_at，各自走库 DDL 默认
（product = UTC CURRENT_TIMESTAMP，product_categories = datetime('now','localtime')），
属既存 schema 差异，不擅自统一。
"""
import datetime
import os
import re
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
PARENT_ID = 30
PARENT_NAME = '回力胶'
NEW_NAME = 'C料80度'
NEW_CODE = '020514'
NEW_LEVEL = 4
NEW_SORT = 14

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '02051401', 'C黑回力胶80度', '1.4m*0.8*110y', '1.4m*0.8*100m', '码', '1码', 1741.5, '1741.5码'),
    (2, '02051402', 'C黑回力胶80度', '1.4m*1.0*110y', '1.4m*1.0*100m', '码', '1码', 1964,   '1964码'),
    (3, '02051403', 'C黑回力胶80度', '1.4m*1.2*110y', '1.4m*1.2*100m', '码', '1码', 943,    '943码'),
    (4, '02051404', 'C黑回力胶80度', '1.4m*0.6*110y', '1.4m*0.6*100m', '码', '1码', 1100,   '1100码'),
    (5, '02051405', 'C黑回力胶80度', '1.4m*1.4*55y',  '1.4m*1.4*50m',  '码', '1码', 550,    '550码'),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 清单 --------------------------------------------------------------
print('=== 5-row checklist (transcribed from zoomed crops) ===')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-8s | %-14s | %-16s | %-16s | %-3s | %-3s | %-7s | %s' % (
        no, code, name, spec, model, base, aux, '%g' % stock, auxq))

# ---- 2. 两层算术自检 ------------------------------------------------------
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    # A) 辅助单位 1码 -> 库存 = 辅助数量 × 1
    m = re.match(r'1(.+)$', aux)
    if not m or m.group(1) != base:
        fail('row %d aux_unit %s inconsistent with base_unit %s' % (no, aux, base))
    q = re.match(r'(\d+(?:\.\d+)?)' + re.escape(base) + r'$', auxq)
    if not q:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    if abs(float(q.group(1)) - stock) > 1e-6:
        fail('row %d stock mismatch: %s x 1 != %g' % (no, q.group(1), stock))
    # B) 规格/型号：前两段尺寸一致，码数 / 米数 = 1.1
    sp, mo = spec.split('*'), model.split('*')
    if len(sp) != 3 or len(mo) != 3 or sp[:2] != mo[:2]:
        fail('row %d spec/model dimension prefix mismatch: %s vs %s' % (no, spec, model))
    sy = re.match(r'(\d+(?:\.\d+)?)y$', sp[2])
    mm = re.match(r'(\d+(?:\.\d+)?)m$', mo[2])
    if not sy or not mm:
        fail('row %d spec/model tail unparsable: %s vs %s' % (no, spec, model))
    ratio = float(sy.group(1)) / float(mm.group(1))
    if abs(ratio - 1.1) > 1e-6:
        fail('row %d yard/meter ratio = %g, expected 1.1' % (no, ratio))
    print('ROW %d CHECK: stock=%g (aux x1 ok) | %sy / %sm = %.2f | dims=%s' % (
        no, stock, sy.group(1), mm.group(1), ratio, '*'.join(sp[:2])))
print('ARITHMETIC: 5/5 rows pass both checks')

codes = [r[1] for r in ROWS]
if len(codes) != 5 or len(set(codes)) != 5 or not all(len(c) == 8 for c in codes):
    fail('codes are not 5 unique 8-digit values')
if not all(c.startswith(NEW_CODE) for c in codes):
    fail('product codes do not share the new category code prefix')
print('CODES: 5 unique 8-digit, all prefixed with new category code', NEW_CODE)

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
      '| categories =', b.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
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
                ('_PROBE_', '_PROBE_', PARENT_ID, 1))
except sqlite3.Error as e:
    fk_on_err = str(e)
    mem.rollback()
print('REHEARSAL FK=ON error =', repr(fk_on_err))
if 'product_weight_categories' not in fk_on_err:
    fail('expected dangling-FK error did not appear; refusing to bypass FK blindly')

mem.execute('PRAGMA foreign_keys = OFF')
cur = mem.cursor()
cur.execute('BEGIN IMMEDIATE')
cur.execute('INSERT INTO product_categories '
            '(category_code, category_name, parent_id, level, sort_order, status) '
            'VALUES (?,?,?,?,?,?)',
            (NEW_CODE, NEW_NAME, PARENT_ID, NEW_LEVEL, NEW_SORT, 1))
probe_cat_id = cur.lastrowid
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    cur.execute('INSERT INTO product '
                '(product_code, product_name, category_id, specification, model, '
                ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
                ' stock_quantity, aux_quantity, preset_price, status) '
                'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (code, name, probe_cat_id, spec, model, None, None,
                 base, aux, None, stock, auxq, None, 1))
mem.commit()
reh = {
    'cat': mem.execute('SELECT COUNT(*) FROM product_categories WHERE category_code=?',
                       (NEW_CODE,)).fetchone()[0],
    'products': mem.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (probe_cat_id,)).fetchone()[0],
    'total_p': mem.execute('SELECT COUNT(*) FROM product').fetchone()[0],
    'total_c': mem.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0],
    'integrity': mem.execute('PRAGMA integrity_check').fetchone()[0],
    'fk_violations': len(list(mem.execute('PRAGMA foreign_key_check'))),
}
print('REHEARSAL =', reh)
if reh != {'cat': 1, 'products': 5, 'total_p': 1323, 'total_c': 206,
           'integrity': 'ok', 'fk_violations': 5}:
    fail('rehearsal did not produce expected state')
mem.close()
print('REHEARSAL PASSED')

# ---- 5. 生产库单事务写入（双表原子）--------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')
print('LIVE connection foreign_keys =', con.execute('PRAGMA foreign_keys').fetchone()[0])
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    parent = cur.execute('SELECT id, category_name, category_code, level FROM product_categories WHERE id=?',
                         (PARENT_ID,)).fetchone()
    if parent != (PARENT_ID, PARENT_NAME, '0205', 3):
        fail('parent node 30 / 回力胶 changed: %r' % (parent,))
    if cur.execute('SELECT COUNT(*) FROM product_categories WHERE category_name=?',
                   (NEW_NAME,)).fetchone()[0]:
        fail('category name already exists')
    if cur.execute('SELECT COUNT(*) FROM product_categories WHERE category_code=?',
                   (NEW_CODE,)).fetchone()[0]:
        fail('category code already exists')
    maxcode = cur.execute('SELECT MAX(category_code) FROM product_categories WHERE parent_id=?',
                          (PARENT_ID,)).fetchone()[0]
    maxsort = cur.execute('SELECT MAX(sort_order) FROM product_categories WHERE parent_id=?',
                          (PARENT_ID,)).fetchone()[0]
    if maxcode != '020513' or maxsort != 13:
        fail('sibling code/sort baseline changed: %s / %s' % (maxcode, maxsort))
    ph = ','.join('?' * len(codes))
    if cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                   codes).fetchone()[0]:
        fail('target product codes already exist')
    before_p = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    before_c = cur.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0]
    if before_p != 1318 or before_c != 205:
        fail('unexpected baseline p=%d c=%d' % (before_p, before_c))

    cur.execute('INSERT INTO product_categories '
                '(category_code, category_name, parent_id, level, sort_order, status) '
                'VALUES (?,?,?,?,?,?)',
                (NEW_CODE, NEW_NAME, PARENT_ID, NEW_LEVEL, NEW_SORT, 1))
    cat_id = cur.lastrowid
    print('NEW CATEGORY ID =', cat_id)
    affected = 0
    for r in ROWS:
        no, code, name, spec, model, base, aux, stock, auxq = r
        cur.execute('INSERT INTO product '
                    '(product_code, product_name, category_id, specification, model, '
                    ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
                    ' stock_quantity, aux_quantity, preset_price, status) '
                    'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (code, name, cat_id, spec, model, None, None,
                     base, aux, None, stock, auxq, None, 1))
        affected += cur.rowcount
    n_cat = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (cat_id,)).fetchone()[0]
    after_p = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    after_c = cur.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0]
    if affected != 5 or n_cat != 5 or after_p != before_p + 5 or after_c != before_c + 1:
        con.rollback()
        fail('write count incorrect (affected=%d n_cat=%d p=%d c=%d), rolled back'
             % (affected, n_cat, after_p, after_c))
    con.commit()
    print('INSERT category=1 products=%d | product %d->%d categories %d->%d' % (
        affected, before_p, after_p, before_c, after_c))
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
node = v.execute('SELECT * FROM product_categories WHERE category_name=?', (NEW_NAME,)).fetchone()
print('=== POST-INSERT VERIFY ===')
print('NEW NODE =', dict(node) if node else None)
got = v.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_code',
                (node['id'],)).fetchall() if node else []
print('rows under new node =', len(got))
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
                        ('aux_quantity', auxq), ('category_id', node['id']), ('status', 1)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    if abs((g['stock_quantity'] or 0) - stock) > 1e-6:
        mismatches.append((code, 'stock_quantity', g['stock_quantity'], stock))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('all NULL columns =', all(all(x[f] is None for f in
      ('barcode', 'cost_price', 'conversion_rate', 'preset_price')) for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('--- read-back ---')
for x in got:
    print(' ', x['product_id'], x['product_code'], x['product_name'],
          repr(x['specification']), repr(x['model']), x['base_unit'], x['aux_unit'],
          x['stock_quantity'], repr(x['aux_quantity']), x['created_at'])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | NEW CATEGORY ID =', node['id'], '| ROLLBACK COPY =', BAK)
