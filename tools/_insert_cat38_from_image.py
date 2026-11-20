"""Insert the 6 喷胶 rows from the user's source-table screenshot into product.

Source: clipboard-2026-11-14T07-25-44-188Z-c87063f6.png (6 data rows).
Category: 喷胶 = product_categories.id 38 / code 0301 / parent 4 (胶粘类),
          level 3, leaf node (0 children), status 1. All 6 rows go to 38.

Decisions (reuse of the 2026-11-14 SOP decision, same as the RA / 粉胶 batches):
  - product_code kept EXACTLY as in the image: 6-digit 030101..030106.
  - All visible columns filled: spec / model / base_unit / aux_unit /
    stock_quantity / aux_quantity. 预设售价1 is masked as ****, so
    preset_price stays NULL. 基本条码 is empty, so barcode / cost_price /
    conversion_rate stay NULL. status = 1.
  - Spaces visible between Chinese text and numbers in 规格/型号 are kept
    as-is (e.g. "多正 13kg" vs "多正87A 12kg"). Historical records contain
    BOTH spaced and unspaced spellings; Product.match_code only strips the
    outer whitespace, so this affects the downstream hit rate (see log).

Column mapping (source header -> product column):
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 辅助单位->aux_unit,
  库存数量->stock_quantity, 辅助数量->aux_quantity, 预设售价1->(masked, NULL)

Safety:
  1. WAL-safe online backup of the current DB before writing.
  2. Arithmetic self-check: 辅助单位 is "1桶" (rate 1) for every row, so
     stock_quantity must equal the numeric part of 辅助数量 ("161桶" -> 161).
  3. Assert all 6 codes are unique and none already exists in product.
  4. Assert category node 38 exists and is named 喷胶.
  5. Single transaction; assert rowcount == 6, else ROLLBACK.
  6. Read back all 6 rows and compare every field.

FK note: product.weight_category_id still carries a dangling FK clause pointing
at the dropped product_weight_categories table (2026-10-14 migration), so any
INSERT under PRAGMA foreign_keys=ON raises "no such table". This one-off
maintenance connection uses FK=OFF, exactly like the preceding delete/insert
scripts. No schema change, no change to the app connection.
"""
import datetime
import os
import re
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
CATEGORY_ID = 38
CATEGORY_NAME = '喷胶'

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1, '030101', '喷胶87A',       '多正 13kg',      '多正87A 12kg',     '桶', '1桶', 161,  '161桶'),
    (2, '030102', '万能喷胶873K',  '多正 15kg',      '多正873K 14kg',    '桶', '1桶', 130,  '130桶'),
    (3, '030103', '喷胶',          '高达211',        '高达211 10kg',     '桶', '1桶', None, None),
    (4, '030104', '喷胶',          '康力211 15kg',   '康力211 14.8kg',   '桶', '1桶', 7,    '7桶'),
    (5, '030105', '白色喷胶',      '芜绿水油性9kg',  '净重8kg',          '桶', '1桶', None, None),
    (6, '030106', '白色喷胶',      '向日葵10KG',     '净重8kg',          '桶', '1桶', None, None),
]


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 2. arithmetic self-check on the transcribed data --------------------
print('=== 6-row checklist (as read from the image) ===')
print('row | code   | name         | spec          | model          | base | aux | stock | aux_qty')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-6s | %-12s | %-13s | %-14s | %-4s | %-3s | %-5s | %s' % (
        no, code, name, spec, model, base, aux,
        '-' if stock is None else stock, auxq or '-'))

checked = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if stock is None:
        if auxq is not None:
            fail('row %d has aux_quantity but no stock' % no)
        continue
    if aux != '1桶':
        fail('row %d aux_unit is not 1桶: %s' % (no, aux))
    q = re.match(r'(\d+(?:\.\d+)?)桶$', auxq or '')
    if not q:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    calc = float(q.group(1)) * 1
    if abs(calc - stock) > 1e-6:
        fail('row %d arithmetic mismatch: %s桶 x 1 = %g, image says %g'
             % (no, q.group(1), calc, stock))
    checked += 1
print('ARITHMETIC SELF-CHECK: %d rows with stock all consistent '
      '(stock = buckets x 1)' % checked)
if checked != 3:
    fail('expected exactly 3 rows with stock')

codes = [r[1] for r in ROWS]
if len(codes) != 6 or len(set(codes)) != 6:
    fail('codes are not 6 unique values')
print('CODES: 6 unique, all 6-digit =', all(len(c) == 6 for c in codes))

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
      '| cat38 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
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
        fail('category node 38 / 喷胶 missing or renamed: %r' % (node,))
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
    if affected != 6 or inserted != 6 or after != before + 6:
        con.rollback()
        fail('insert count incorrect (affected=%d cat38=%d total=%d), rolled back'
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
print('cat38 rows =', len(got))
print('codes match (sorted) =', sorted(x['product_code'] for x in got) == sorted(codes))
print('all category_id=38 =', all(x['category_id'] == CATEGORY_ID for x in got))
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
print('node 38 =', tuple(_n) if _n else None)
print('--- read-back ---')
for x in got:
    print(' ', dict(x))
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE')
