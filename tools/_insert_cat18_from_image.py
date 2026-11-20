# -*- coding: utf-8 -*-
"""把用户截图里的 8 条腊光纸商品插入 product，全部挂到节点 18 / 腊光纸。

Source: clipboard-2026-11-14T08-23-30-352Z-3f066b9d.png
识读方式：Pillow 按「行组 × 左右列块」4x + 型号列 6x + 歧义处 8x 逐格核对
（tools/_crop_laguang_image.py，输出在 tools/_crops_20261114/）。
交叉确认过：行2 品名是「蜡光纸」（不是「黑色蜡光纸」）；行3/4 规格为空；
规格 *450张 而型号 *410张 是两列真实差异；行8「张」属基本单位列，不属于型号。

口径（沿用 2026-11-14 用户已拍板的批量维护决定）：
  - 编号按图片原样 010801..010808（6 位，与刚删掉的旧 8 条编号相同）。
  - 图片可见列全部填写；预设售价1 为 **** 脱敏 -> preset_price NULL；
    基本条码全空 -> barcode NULL；空格一律 NULL（不填 0 / ''）。
  - 型号 -> model，辅助单位 -> aux_unit（值是「1令」/「1张」，不是条码列）。
  - category_id=18, status=1；created_at 不指定，走库 DDL 默认（UTC）。

列映射：商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 基本条码->barcode(NULL),
  辅助单位->aux_unit, 库存数量->stock_quantity, 辅助数量->aux_quantity,
  预设售价1->(脱敏 NULL)。cost_price / conversion_rate / preset_price 留 NULL。

安全链：清单打印 -> 算术自检（辅助单位 1<单位> 换算率 1，库存=辅助数量×1，
且规格/型号前缀一致排除串行） -> 8 码唯一且库中零冲突 -> 节点名断言
-> WAL 在线备份 -> FK=OFF 单事务插入 -> 逐字段读回（含 model）-> 独立进程复核。

FK=OFF 理由：product.weight_category_id 悬空外键指向已 DROP 的
product_weight_categories，FK=ON 下 INSERT 会报 no such table；不改 schema。
"""
import datetime
import os
import re
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
CATEGORY_ID = 18
CATEGORY_NAME = '腊光纸'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '010801', '蜡光纸',     '97*72cm*450张', '97*72cm*410张',      '令', '1令', 699,  '699令'),
    (2, '010802', '蜡光纸',     '60*90cm*450张', '60*90cm*410张',      '令', '1令', 578,  '578令'),
    (3, '010803', '黑色蜡光纸', None,            '100*75*500张',       '令', '1令', None, None),
    (4, '010804', '黑色蜡光纸', None,            '98*73*470张',        '令', '1令', None, None),
    (5, '010805', '印刷蜡光纸', '定制',          '23g半透明67*97cm',   '张', '1张', None, None),
    (6, '010806', '印刷蜡光纸', '定制70*110cm',  '印黑色VERAWANG字母', '张', '1张', None, None),
    (7, '010807', '印刷蜡光纸', '定制70*70cm',   '印黑色VERAWANG字母', '张', '1张', None, None),
    (8, '010808', '印刷蜡光纸', '定制78*110cm',  '23克半透明印银色V字', '张', '1张', None, None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 1. 打印硬编码清单 ----------------------------------------------------
print('=== 8-row checklist (transcribed from zoomed crops) ===')
print('row | code   | name       | spec           | model                | base | aux | stock | aux_qty')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-10s | %-14s | %-20s | %-4s | %-3s | %-5s | %s' % (
        no, code, name, spec or '-', model, base, aux,
        '-' if stock is None else ('%g' % stock), auxq or '-'))

# ---- 2. 算术 / 一致性自检 -------------------------------------------------
checked = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    m = re.match(r'1(.+)$', aux or '')
    if not m or m.group(1) != base:
        fail('row %d aux_unit %s inconsistent with base_unit %s' % (no, aux, base))
    if stock is None:
        if auxq is not None:
            fail('row %d has aux_quantity but no stock' % no)
        continue
    q = re.match(r'(\d+(?:\.\d+)?)' + re.escape(base) + r'$', auxq or '')
    if not q:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    calc = float(q.group(1)) * 1
    if abs(calc - stock) > 1e-6:
        fail('row %d arithmetic mismatch: %s x 1 = %g, image says %g'
             % (no, q.group(1), calc, stock))
    checked += 1
print('ARITHMETIC: %d rows with stock all consistent (stock = aux_qty x 1), '
      '6 rows empty (kept NULL)' % checked)
if checked != 2:
    fail('expected exactly 2 rows with stock')

# 行1/2 规格与型号前缀必须一致，防止串行 / 数字看错
for no in (1, 2):
    spec, model = ROWS[no - 1][3], ROWS[no - 1][4]
    if spec.split('*')[:2] != model.split('*')[:2]:
        fail('row %d spec/model prefix mismatch: %s vs %s' % (no, spec, model))
    print('ROW %d PREFIX MATCH: %s | spec=%s model=%s' % (
        no, '*'.join(spec.split('*')[:2]), spec, model))

codes = [r[1] for r in ROWS]
if len(codes) != 8 or len(set(codes)) != 8 or not all(len(c) == 6 for c in codes):
    fail('codes are not 8 unique 6-digit values')
print('CODES: 8 unique 6-digit, 010801..010808')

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
      '| cat18 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                             (CATEGORY_ID,)).fetchone()[0])
b.close()

# ---- 4. 断言式单事务写入 --------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')   # see module docstring
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    node = cur.execute('SELECT id, category_name FROM product_categories WHERE id=?',
                       (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_NAME):
        fail('category node 18 / 腊光纸 missing or renamed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    dup = cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                      codes).fetchone()[0]
    if dup:
        fail('%d target codes already exist' % dup)
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if before != 1310:
        fail('unexpected product baseline %d (expected 1310 after the 8-row delete)' % before)
    sql = ('INSERT INTO product '
           '(product_code, product_name, category_id, specification, model, '
           ' barcode, cost_price, base_unit, aux_unit, conversion_rate, '
           ' stock_quantity, aux_quantity, preset_price, status) '
           'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)')
    affected = 0
    for r in ROWS:
        no, code, name, spec, model, base, aux, stock, auxq = r
        cur.execute(sql, (code, name, CATEGORY_ID, spec, model, None, None,
                          base, aux, None, stock, auxq, None, 1))
        affected += cur.rowcount
    inserted = cur.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                           (CATEGORY_ID,)).fetchone()[0]
    after = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
    if affected != 8 or inserted != 8 or after != before + 8:
        con.rollback()
        fail('insert count incorrect (affected=%d cat18=%d total=%d), rolled back'
             % (affected, inserted, after))
    con.commit()
    print('INSERT affected =', affected, '| product total %d -> %d' % (before, after))
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()

# ---- 5. 逐字段读回（含 model）-------------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
got = v.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_code',
                (CATEGORY_ID,)).fetchall()
print('=== POST-INSERT VERIFY ===')
print('product total =', v.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('cat18 rows =', len(got))
print('codes match =', sorted(x['product_code'] for x in got) == sorted(codes))
by_code = {x['product_code']: x for x in got}
mismatches = []
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    g = by_code[code]
    for field, want in (('product_name', name), ('specification', spec),
                        ('model', model), ('base_unit', base),
                        ('aux_unit', aux), ('aux_quantity', auxq),
                        ('category_id', CATEGORY_ID), ('status', 1)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    if stock is None:
        if g['stock_quantity'] is not None:
            mismatches.append((code, 'stock_quantity', g['stock_quantity'], None))
    elif abs((g['stock_quantity'] or 0) - stock) > 1e-6:
        mismatches.append((code, 'stock_quantity', g['stock_quantity'], stock))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('barcode/cost_price/conversion_rate/preset_price all NULL =',
      all(all(x[f] is None for f in ('barcode', 'cost_price',
                                     'conversion_rate', 'preset_price')) for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
print('--- read-back (id | code | name | spec | model | base | aux | stock | auxqty | created_at) ---')
for x in got:
    print(' ', x['product_id'], x['product_code'], x['product_name'],
          repr(x['specification']), repr(x['model']), x['base_unit'],
          x['aux_unit'], x['stock_quantity'], repr(x['aux_quantity']), x['created_at'])
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE | ROLLBACK COPY =', BAK)
