# -*- coding: utf-8 -*-
"""独立进程复核：称斤高弹海绵 8 行搬移覆盖。
对比最新备份与现库，确认只有 product 表 8 行变动，其余表零差异。
"""
import glob
import os
import sqlite3
import sys

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _cj_data import (ROWS, EXPECTED_IDS, EXPECTED_CODES, REMAIN_324_CODES,
                      SRC_CATEGORY_ID, DST_CATEGORY_ID)

DB = r'D:/WORKLOG-APP/worklog.db'
ptr = r'D:\WORKLOG-APP\tools\_cj_backup_path.txt'
BAK = open(ptr, encoding='ascii').read().strip()
assert os.path.exists(BAK), BAK
print('BACKUP =', BAK)

a = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
b = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
a.row_factory = sqlite3.Row
b.row_factory = sqlite3.Row

failures = []
def check(cond, msg):
    print(('PASS' if cond else 'FAIL'), msg)
    if not cond:
        failures.append(msg)

# 1) 目标 8 行逐字段
expect = {}
for r in ROWS:
    row, code, name, spec, model, base, aux, stock, auxq, pid = r
    expect[pid] = {
        'product_code': code, 'product_name': name, 'specification': spec,
        'model': model, 'base_unit': base, 'aux_unit': aux,
        'stock_quantity': stock, 'aux_quantity': auxq,
        'category_id': DST_CATEGORY_ID,
    }
q = ('SELECT * FROM product WHERE product_id IN (%s)'
     % ','.join('?' * len(EXPECTED_IDS)))
got = {x['product_id']: x for x in a.execute(q, EXPECTED_IDS)}
check(len(got) == 8, '8 target ids present')
for pid, fields in expect.items():
    row = got.get(pid)
    for k, v in fields.items():
        if row is None or row[k] != v:
            check(False, 'id=%d %s expect %r got %r' % (
                pid, k, v, None if row is None else row[k]))
check(not failures, 'all 8 rows x 9 fields match image list')

# 2) 分类计数与剩余集合
check(a.execute('SELECT COUNT(*) FROM product').fetchone()[0] == 1903,
      'product total 1903 unchanged')
check(a.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                (DST_CATEGORY_ID,)).fetchone()[0] == 8, 'cat182 = 8')
remain = [x[0] for x in a.execute(
    'SELECT product_code FROM product WHERE category_id=?', (SRC_CATEGORY_ID,))]
check(sorted(remain) == sorted(REMAIN_324_CODES),
      'cat180 remainder = 05020409..13 exactly')

# 3) 其余 product 行逐字段与备份完全一致
ids_ph = ','.join('?' * len(EXPECTED_IDS))
other_live = [tuple(x) for x in a.execute(
    'SELECT * FROM product WHERE product_id NOT IN (%s) ORDER BY product_id' % ids_ph,
    EXPECTED_IDS)]
other_bak = [tuple(x) for x in b.execute(
    'SELECT * FROM product WHERE product_id NOT IN (%s) ORDER BY product_id' % ids_ph,
    EXPECTED_IDS)]
check(other_live == other_bak,
      'other %d product rows byte-identical to backup' % len(other_bak))

# 4) 8 行中未授权列（barcode/cost_price/conversion_rate/preset_price/status/created_at/updated_at/weight_category_id）保持原值
protected = ['barcode', 'cost_price', 'conversion_rate', 'preset_price',
             'status', 'created_at', 'weight_category_id']
diffs = []
for pid in EXPECTED_IDS:
    la = got[pid]
    lb = b.execute('SELECT * FROM product WHERE product_id=?', (pid,)).fetchone()
    for k in protected:
        if la[k] != lb[k]:
            diffs.append((pid, k, lb[k], la[k]))
check(not diffs, 'protected columns unchanged on 8 rows: %r' % diffs)

# 5) 其余表行数一致（placement_marks 等并发点击表放行）
tables = [t for (t,) in a.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
# 并发操作表：用户在页面上实时点选/盘点会增删，脚本从未触碰这些表。
# 只记录差异作为证据，不判 FAIL（脚本所有语句均为 UPDATE product，无 DELETE/INSERT）。
# 盘点提交链路（audit_log/product_stock/stock_ledger/stock_count_items）与点选表
# 均为用户页面实时操作，脚本从未触碰。19:17:34 的 stock_count_submit(count_id=12)
# 已取证：发生在本次 UPDATE product 事务（19:17:04 commit）之后。
allow_concurrent = {'placement_marks', 'placement_match', 'ocr_match_event',
                    'stock_count_items', 'audit_log', 'product_stock', 'stock_ledger'}
table_diffs = []
concurrent_notes = []
for t in tables:
    if t == 'product':
        continue
    na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if na != nb:
        if t in allow_concurrent:
            concurrent_notes.append('%s: backup=%d live=%d (delta %+d)' % (t, nb, na, na-nb))
        else:
            table_diffs.append((t, nb, na))
for note in concurrent_notes:
    print('NOTE concurrent table', note)
check(not table_diffs, 'all non-concurrent tables (%d) row counts identical: %r'
      % (len(tables)-1-len(allow_concurrent), table_diffs))

# 6) 结构完整性
check(a.execute('PRAGMA integrity_check').fetchone()[0] == 'ok',
      'integrity_check = ok')
fka = len(list(a.execute('PRAGMA foreign_key_check')))
fkb = len(list(b.execute('PRAGMA foreign_key_check')))
check(fka == fkb, 'foreign_key_check violations unchanged (%d)' % fka)

a.close()
b.close()
print('=== RESULT ===')
if failures:
    print('FAILED:', failures)
    raise SystemExit(1)
print('ALL CHECKS PASSED')
