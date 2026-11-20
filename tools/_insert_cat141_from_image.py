"""Insert the 29 RA-category rows from the user's source-table screenshot into product.

Source: clipboard-2026-11-14T04-58-10-784Z-c811043b.png (29 data rows).
Decisions confirmed by the user (2026-11-14):
  - product_code kept EXACTLY as in the image: first 24 rows are 8-digit
    02060401..02060424, last 5 rows are 9-digit 020600425..020600429.
  - All visible columns filled: spec / model / base_unit / aux_unit /
    stock_quantity / aux_quantity. Preset price is masked as **** in the
    image, so preset_price stays NULL. barcode / cost_price / conversion_rate
    are empty in the source and stay NULL.
  - category_id = 141 (RA category node).

Column mapping (source header -> product column):
  商品编号->product_code, 商品全名->product_name, 规格->specification,
  型号->model, 基本单位->base_unit, 辅助单位->aux_unit,
  库存数量->stock_quantity, 辅助数量->aux_quantity, 预设售价1->(masked, NULL)

Safety:
  1. WAL-safe online backup of the current DB (1260 rows) before writing.
  2. Self-check: every row with a numeric stock must satisfy
     stock = pieces * yards_per_piece + loose, parsed from aux_unit/aux_quantity.
     This catches mis-read rows / row misalignment from the image.
  3. Assert all 29 codes are unique and none already exists in product.
  4. Assert category node 141 exists.
  5. Single transaction; assert rowcount == 29, else ROLLBACK.
  6. Read back all 29 rows and compare every field.

FK note: product.weight_category_id still has a dangling FK clause pointing at
the dropped product_weight_categories table (2026-10-14 migration), so INSERT
under PRAGMA foreign_keys=ON raises "no such table". This one-off maintenance
connection uses FK=OFF, exactly like the preceding delete script. No schema change.
"""
import datetime
import os
import re
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
STAMP = datetime.datetime.now().strftime('%Y%m%d_%H%M')
BAK = r'D:/BAK/worklog_%s.db' % STAMP
CATEGORY_ID = 141

# (row_no, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '02060401',  'RA弹力胶 白色',      '1.4*1.0*92y',        None, '码', '1支=92码',  2409.0,  '26支17码'),
    (2,  '02060402',  'RA弹力胶 白色',      '1.4*1.5*92y',        None, '码', '1支=92码',  3323.0,  '36支11码'),
    (3,  '02060403',  'RA弹力胶 白色',      '1.4*2.0*46y',        None, '码', '1支=46码',  1267.0,  '27支25码'),
    (4,  '02060404',  'RA弹力胶 白色',      '1.4*2.5*46y',        None, '码', '1支=46码',  80.5,    '1支34.5码'),
    (5,  '02060405',  'RA弹力胶 白色',      '1.4*3.0*46y',        None, '码', '1支=46码',  687.5,   '14支43.5码'),
    (6,  '02060406',  'RA弹力胶 白色',      '1.4*3.5*46y',        None, '码', '1支=46码',  None,    None),
    (7,  '02060407',  'RA弹力胶 白色',      '1.4*4.0*46y',        None, '码', '1支=46码',  None,    None),
    (8,  '02060408',  'RA弹力胶 白色',      '1.4*5.0*46y',        None, '码', '1支=46码',  54.0,    '1支8码'),
    (9,  '02060409',  'RA弹力胶黑色',       '1.4*1.0*92y',        None, '码', '1支=92码',  3852.5,  '41支80.5码'),
    (10, '02060410',  'RA弹力胶黑色',       '1.4*1.5*92y',        None, '码', '1支=92码',  1508.0,  '16支36码'),
    (11, '02060411',  'RA弹力胶黑色',       '1.4*2.0*46y',        None, '码', '1支=46码',  786.5,   '17支4.5码'),
    (12, '02060412',  'RA弹力胶黑色',       '1.4*2.5*46y',        None, '码', '1支=46码',  472.5,   '10支12.5码'),
    (13, '02060413',  'RA弹力胶黑色',       '1.4*3.0*46y',        None, '码', '1支=46码',  882.5,   '19支8.5码'),
    (14, '02060424',  'RA弹力胶黑色',       '1.4*3.5*46y',        None, '码', '1支=46码',  None,    None),
    (15, '02060414',  'RA弹力胶 白色',      '1.5*1.0*92y',        None, '码', '1支=92码',  None,    None),
    (16, '02060415',  'RA弹力胶 白色',      '1.5*1.5*92y',        None, '码', '1支=92码',  66.0,    '66码'),
    (17, '02060416',  'RA弹力胶 白色',      '1.5*2.0*46y',        None, '码', '1支=46码',  None,    None),
    (18, '02060417',  'RA弹力胶 白色',      '1.5*2.5*46y',        None, '码', '1支=46码',  None,    None),
    (19, '02060418',  'RA弹力胶 白色',      '1.5*3.0*46y',        None, '码', '1支=46码',  None,    None),
    (20, '02060419',  'RA弹力胶黑色',       '1.5*1.0*92y',        None, '码', '1支=92码',  1708.0,  '18支52码'),
    (21, '02060420',  'RA弹力胶黑色',       '1.5*1.5*92y',        None, '码', '1支=92码',  2739.0,  '29支71码'),
    (22, '02060421',  'RA弹力胶黑色',       '1.5*2.0*46y',        None, '码', '1支=46码',  None,    None),
    (23, '02060422',  'RA弹力胶黑色',       '1.5*2.5*46y',        None, '码', '1支=46码',  None,    None),
    (24, '02060423',  'RA弹力胶黑色',       '1.5*3.0*46y',        None, '码', '1支=46码',  None,    None),
    (25, '020600427', 'RA弹力胶黑色',       '1.5m*3m*10厘',       None, '张', '1张',       None,    None),
    (26, '020600425', '订做RA白弹大纸管',   '1.45m*足1.5*足100y', '1.45*1.4*91m', '码', '1支=100码', None,  None),
    (27, '020600429', '订做RA白弹大纸管',   '1.4m*足1.0*足100y',  '1.4*1.0*91m',  '码', '1支=100码', 100.0, '1支'),
    (28, '020600426', '订做RA白弹大纸管',   '1.4m*足1.5*足100y',  '1.4*1.4*91m',  '码', '1支=100码', 4900.0, '49支'),
    (29, '020600428', '订做RA白弹大纸管',   '1.4m*足2.0*足100y',  '1.4*2.0*91m',  '码', '1支=100码', 6600.0, '66支'),
]

NUM = r'(\d+(?:\.\d+)?)'


def fail(msg):
    raise SystemExit('ABORT: ' + msg)


# ---- 2. arithmetic self-check on the transcribed data --------------------
print('=== 29-row checklist (as read from the image) ===')
print('row | code       | name             | spec                 | model          | base | aux_unit   | stock   | aux_qty')
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    print('%3d | %-10s | %-16s | %-20s | %-14s | %-4s | %-10s | %-7s | %s' % (
        no, code, name, spec, model or '-', base, aux,
        '-' if stock is None else ('%g' % stock), auxq or '-'))

checked = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if stock is None:
        continue
    m = re.match(r'1支=' + NUM + r'码$', aux)
    if not m:
        fail('row %d aux_unit cannot yield yards_per_piece: %s' % (no, aux))
    ypp = float(m.group(1))
    pm = re.match(r'(?:' + NUM + r'支)?(?:' + NUM + r'码)?$', auxq or '')
    if not pm:
        fail('row %d aux_quantity unparsable: %s' % (no, auxq))
    pieces = float(pm.group(1) or 0)
    loose = float(pm.group(2) or 0)
    calc = pieces * ypp + loose
    if abs(calc - stock) > 1e-6:
        fail('row %d arithmetic mismatch: %g支 x %g码 + %g = %g, image says %g'
             % (no, pieces, ypp, loose, calc, stock))
    checked += 1
print('ARITHMETIC SELF-CHECK: %d rows with stock all consistent '
      '(stock = pieces*ypp + loose)' % checked)

codes = [r[1] for r in ROWS]
if len(codes) != 29 or len(set(codes)) != 29:
    fail('codes are not 29 unique values')
print('CODES: 29 unique; 8-digit = %d, 9-digit = %d' % (
    sum(1 for c in codes if len(c) == 8), sum(1 for c in codes if len(c) == 9)))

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
      '| cat141 =', b.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                              (CATEGORY_ID,)).fetchone()[0])
b.close()

# ---- 3-5. guarded insert --------------------------------------------------
con = sqlite3.connect(DB, timeout=30)
con.execute('PRAGMA busy_timeout = 30000')
con.execute('PRAGMA foreign_keys = OFF')   # see module docstring
try:
    cur = con.cursor()
    cur.execute('BEGIN IMMEDIATE')
    if cur.execute('SELECT COUNT(*) FROM product_categories WHERE id=?',
                   (CATEGORY_ID,)).fetchone()[0] != 1:
        fail('category node 141 missing')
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
    if affected != 29 or inserted != 29 or after != before + 29:
        con.rollback()
        fail('insert count incorrect (affected=%d cat141=%d total=%d), rolled back'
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
print('cat141 rows =', len(got))
print('codes match (sorted) =', sorted(x['product_code'] for x in got) == sorted(codes))
print('all category_id=141 =', all(x['category_id'] == 141 for x in got))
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
print('preset_price all NULL =', all(x['preset_price'] is None for x in got))
print('status all 1 =', all(x['status'] == 1 for x in got))
print('integrity_check =', v.execute('PRAGMA integrity_check').fetchone()[0])
_n = v.execute('SELECT id,category_code,category_name '
               'FROM product_categories WHERE id=141').fetchone()
print('node 141 =', tuple(_n) if _n else None)
print('--- sample read-back (first / last) ---')
for x in (got[0], got[-1]):
    print(' ', dict(x))
v.close()
if mismatches:
    fail('read-back mismatch; restore from %s' % BAK)
print('DONE')
