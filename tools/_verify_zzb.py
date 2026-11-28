# -*- coding: utf-8 -*-
"""独立进程复核：珍珠棒 11 行新增。"""
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _zzb_data import ROWS, EXPECTED_CODES, CATEGORY_ID, CATEGORY_NAME

DB = r'D:/WORKLOG-APP/worklog.db'
BAK = open(r'D:\WORKLOG-APP\tools\_zzb_backup_path.txt', encoding='ascii').read().strip()
assert os.path.exists(BAK), BAK
print('BACKUP =', BAK)

a = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
a.row_factory = sqlite3.Row

failures = []
def check(cond, msg):
    print(('PASS' if cond else 'FAIL'), msg)
    if not cond:
        failures.append(msg)

# 1) 11 行逐字段
q = 'SELECT * FROM product WHERE category_id=? ORDER BY product_code'
got = {x['product_code']: x for x in a.execute(q, (CATEGORY_ID,))}
check(len(got) == 11, 'cat60 has exactly 11 rows')
mismatch = []
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    x = got.get(code)
    if x is None:
        mismatch.append((code, 'MISSING'))
        continue
    fields = {'product_name': name, 'category_id': CATEGORY_ID,
              'specification': spec, 'model': model, 'base_unit': base,
              'aux_unit': aux, 'stock_quantity': stock, 'aux_quantity': auxq,
              'barcode': None, 'cost_price': None, 'conversion_rate': None,
              'preset_price': None, 'status': 1}
    for k, v in fields.items():
        if x[k] != v:
            mismatch.append((code, k, v, x[k]))
check(not mismatch, 'all 11 rows x 13 fields match checklist: %r' % mismatch)
check(sorted(got) == EXPECTED_CODES, 'code set = 050301..050311')

# 2) 其他 product 行与备份逐字节一致
ph = ','.join('?' * 11)
new_ids = [x['product_id'] for x in got.values()]
other_live = [tuple(x) for x in a.execute(
    'SELECT * FROM product WHERE product_id NOT IN (%s) ORDER BY product_id' % ph, new_ids)]
other_bak = [tuple(x) for x in b.execute(
    'SELECT * FROM product WHERE product_id NOT IN (%s) ORDER BY product_id' % ph, new_ids)]
check(other_live == other_bak,
      'other %d pre-existing product rows byte-identical to backup' % len(other_bak))

# 3) 备份中原先 1903 行全部仍存在
bak_ids = {x[0] for x in b.execute('SELECT product_id FROM product')}
live_ids = {x[0] for x in a.execute('SELECT product_id FROM product')}
check(bak_ids <= live_ids, 'all 1903 pre-existing product ids still present')
check(len(live_ids - bak_ids) == 11, 'exactly 11 new product ids')

# 4) 其余表行数一致（并发操作表放行并取证）
allow = {'placement_marks', 'placement_match', 'ocr_match_event',
         'stock_count_items', 'audit_log', 'product_stock', 'stock_ledger'}
tables = [t for (t,) in a.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
diffs = []
notes = []
for t in tables:
    if t == 'product':
        continue
    na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if na != nb:
        (notes if t in allow else diffs).append((t, nb, na))
for n in notes:
    print('NOTE concurrent', n)
check(not diffs, 'all non-concurrent tables identical: %r' % diffs)

# 5) 完整性
check(a.execute('PRAGMA integrity_check').fetchone()[0] == 'ok', 'integrity_check = ok')
fka = len(list(a.execute('PRAGMA foreign_key_check')))
fkb = len(list(b.execute('PRAGMA foreign_key_check')))
check(fka == fkb, 'foreign_key_check violations unchanged (%d)' % fka)

a.close(); b.close()
print('=== RESULT ===')
if failures:
    print('FAILED:', failures); raise SystemExit(1)
print('ALL CHECKS PASSED')
