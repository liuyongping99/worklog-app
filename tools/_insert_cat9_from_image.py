"""Insert the 19 其它类 rows from the user's source-table screenshot into product.

Source: clipboard-2026-11-14T07-36-19-775Z-8820ac59.png (19 data rows).
Category: 其它类 = product_categories.id 9 / code 08 / parent 1 (商品), level 2,
          status 1. The user wrote 「其他类」; the DB spells it 「其它类」.
          All 19 rows go DIRECTLY to node 9 (as instructed), even though node 9
          has one child 「编织袋」(id 97, code 0817) whose code coincides with
          row 17's product_code 0817 / product_name 编织袋. This overlap is
          reported to the user, not silently resolved.

Decisions (reuse of the 2026-11-14 SOP decision, same as RA / 粉胶 / 喷胶):
  - product_code kept EXACTLY as in the image: 4-digit 0801..0819.
    NOTE: this is the FIRST 4-digit code in the DB (existing are 6/8/9 digit).
  - All visible columns filled: spec / model / base_unit / aux_unit /
    stock_quantity / aux_quantity. 预设售价1 is masked as ****, so
    preset_price stays NULL. 基本条码 is empty, so barcode / cost_price /
    conversion_rate stay NULL. status = 1.
  - Empty source cells become NULL (spec / model / aux_unit / aux_quantity).
    Row 17 really has 辅助单位 AND 辅助数量 empty but 库存数量 = 40 — kept
    as-is, no guessed "1元" (宁可空着也不给错值).
  - 规格 uses half-width parentheses as shown: "(机打)" / "(手打)".

Column mapping (source header -> product column):
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 辅助单位->aux_unit,
  库存数量->stock_quantity, 辅助数量->aux_quantity, 预设售价1->(masked, NULL)

Safety:
  1. WAL-safe online backup of the current DB before writing.
  2. Arithmetic self-check: 辅助单位 is "1<unit>" (rate 1) for 18 rows, so
     stock_quantity must equal the numeric part of 辅助数量, and <unit> must
     equal 基本单位. 6 rows with stock pass. One explicit exception: row 17
     has stock=40 but no 辅助单位/辅助数量 (source is empty); assert exactly
     one such exception instead of forcing the formula.
  3. Assert all 19 codes are unique, 4-digit, and none already exists.
  4. Assert category node 9 exists and is named 其它类.
  5. Single transaction; assert rowcount == 19, else ROLLBACK.
  6. Read back all 19 rows and compare every field.

FK note: product.weight_category_id still carries a dangling FK clause pointing
at the dropped product_weight_categories table (2026-10-14 migration), so any
INSERT under PRAGMA foreign_keys=ON raises "no such table". This one-off
maintenance connection uses FK=OFF. No schema change.
"""
import datetime
import os
import re
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
CATEGORY_ID = 9
CATEGORY_NAME = '其它类'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '0801', '打包带',   '(机打)',     None, '卷', '1卷', 141,   '141卷'),
    (2,  '0802', '打包带',   '(手打)',     None, '卷', '1卷', None,  None),
    (3,  '0803', '打包带',   '玫红色',     None, '卷', '1卷', None,  None),
    (4,  '0804', '打包带',   '蓝色',       None, '卷', '1卷', None,  None),
    (5,  '0805', '打包带',   '绿色',       None, '卷', '1卷', None,  None),
    (6,  '0806', '打包带',   '白色',       None, '卷', '1卷', 9,     '9卷'),
    (7,  '0807', '拉伸膜',   '透明',       None, '卷', '1卷', 5,     '5卷'),
    (8,  '0808', '拉伸膜',   '蓝色',       None, '卷', '1卷', None,  None),
    (9,  '0809', '复热熔膜', '1.42M*0.3',  None, '码', '1码', None,  None),
    (10, '0810', '复热熔膜', '1.5M*0.3',   None, '码', '1码', None,  None),
    (11, '0811', '卖废品',   None,         None, '斤', '1斤', None,  None),
    (12, '0812', '加工费',   None,         None, '件', '1件', None,  None),
    (13, '0813', '过不干胶', None,         None, '码', '1码', 22,    '22码'),
    (14, '0814', '草绳',     None,         None, '斤', '1斤', 131.7, '131.7斤'),
    (15, '0815', '税金',     None,         None, '元', '1元', None,  None),
    (16, '0816', '皮革木板', None,         None, '块', '1块', 758,   '758块'),
    (17, '0817', '编织袋',   None,         None, '元', None, 40,    None),
    (18, '0818', '运费',     None,         None, '元', '1元', None,  None),
    (19, '0819', '开版费',   None,         None, '色', '1色', None,  None),
]

# Rows where the source genuinely has stock but no aux unit/quantity.
STOCK_ONLY_EXCEPTIONS = {17}


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 2. arithmetic self-check on the transcribed data --------------------
print('=== 19-row checklist (as read from the image) ===')
print('row | code | name     | spec      | base | aux | stock  | aux_qty')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-4s | %-8s | %-9s | %-4s | %-3s | %-6s | %s' % (
        no, code, name, spec or '-', base, aux or '-',
        '-' if stock is None else ('%g' % stock), auxq or '-'))

checked = 0
exceptions = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if stock is None:
        if auxq is not None:
            fail('row %d has aux_quantity but no stock' % no)
        if aux is not None and not re.match(r'1' + re.escape(base) + r'$', aux):
            fail('row %d aux_unit %s does not match base_unit %s' % (no, aux, base))
        continue
    if auxq is None:
        if no not in STOCK_ONLY_EXCEPTIONS:
            fail('row %d has stock but no aux_quantity (undeclared exception)' % no)
        if aux is not None:
            fail('row %d exception should also have empty aux_unit' % no)
        exceptions += 1
        continue
    m = re.match(r'1(.+)$', aux or '')
    if not m or m.group(1) != base:
        fail('row %d aux_unit %s inconsistent with base_unit %s' % (no, aux, base))
    q = re.match(r'(\d+(?:\.\d+)?)' + re.escape(base) + r'$', auxq)
    if not q:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    calc = float(q.group(1)) * 1
    if abs(calc - stock) > 1e-6:
        fail('row %d arithmetic mismatch: %s x 1 = %g, image says %g'
             % (no, q.group(1), calc, stock))
    checked += 1
print('ARITHMETIC SELF-CHECK: %d rows consistent (stock = qty x 1), '
      '%d declared exception(s)' % (checked, exceptions))
if checked != 6 or exceptions != len(STOCK_ONLY_EXCEPTIONS):
    fail('unexpected check counts')

codes = [r[1] for r in ROWS]
if len(codes) != 19 or len(set(codes)) != 19:
    fail('codes are not 19 unique values')
if not all(len(c) == 4 for c in codes):
    fail('not all codes are 4-digit')
print('CODES: 19 unique, all 4-digit (first 4-digit codes in this DB)')

# ---- 1. backup current state BEFORE writing ------------------------------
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
      '| cat9 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                            (CATEGORY_ID,)).fetchone()[0])
b.close()

# ---- 3-5. guarded insert --------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')   # see module docstring
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    node = cur.execute('SELECT id,category_name FROM product_categories WHERE id=?',
                       (CATEGORY_ID,)).fetchone()
    if node != (CATEGORY_ID, CATEGORY_NAME):
        fail('category node 9 / 其它类 missing or renamed: %r' % (node,))
    ph = ','.join('?' * len(codes))
    dup = cur.execute('SELECT COUNT(*) FROM product WHERE product_code IN (%s)' % ph,
                      codes).fetchone()[0]
    if dup:
        fail('%d target codes already exist' % dup)
    before = cur.execute('SELECT COUNT(*) FROM product').fetchone()[0]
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
    if affected != 19 or inserted != 19 or after != before + 19:
        con.rollback()
        fail('insert count incorrect (affected=%d cat9=%d total=%d), rolled back'
             % (affected, inserted, after))
    con.commit()
    print('INSERT affected =', affected, '| product total %d -> %d' % (
        before, after))
except SystemExit:
    con.rollback()
    raise
except Exception:
    con.rollback()
    raise
finally:
    con.close()

# ---- 6. read-back verification -------------------------------------------
v = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
v.row_factory = sqlite3.Row
got = v.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_code',
                (CATEGORY_ID,)).fetchall()
print('=== POST-INSERT VERIFY ===')
print('product total =', v.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('cat9 rows =', len(got))
print('codes match (sorted) =', sorted(x['product_code'] for x in got) == sorted(codes))
print('all category_id=9 =', all(x['category_id'] == CATEGORY_ID for x in got))
by_code = {x['product_code']: x for x in got}
mismatches = []
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    g = by_code[code]
    for field, want in (('product_name', name), ('specification', spec),
                        ('model', model), ('base_unit', base),
                        ('aux_unit', aux), ('aux_quantity', auxq)):
        if g[field] != want:
            mismatches.append((code, field, g[field], want))
    if stock is None:
        if g['stock_quantity'] is not None:
            mismatches.append((code, 'stock_quantity', g['stock_quantity'], None))
    elif abs((g['stock_quantity'] or 0) - stock) > 1e-6:
        mismatches.append((code, 'stock_quantity', g['stock_quantity'], stock))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
print('preset_price / barcode / cost_price / conversion_rate all NULL =',
      all(all(x[f] is None for f in ('preset_price', 'barcode', 'cost_price',
                                     'conversion_rate')) for x in got))
print('status all 1 =', all(x['status'] == 1 for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
_n = v.execute('SELECT id,category_code,category_name '
               'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node 9 =', tuple(_n) if _n else None)
print('--- read-back (code/name/spec/base/aux/stock/auxqty) ---')
for x in got:
    print(' ', x['product_code'], x['product_name'], repr(x['specification']),
          x['base_unit'], repr(x['aux_unit']), x['stock_quantity'],
          repr(x['aux_quantity']))
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE')
