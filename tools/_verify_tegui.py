# -*- coding: utf-8 -*-
"""特规海绵 36 行独立复核：换进程 + 换查询方式逐字段读回，
对比 WAL 备份逐表行数、约束、文本快照影响面，并探活 5050。
"""
import os
import sqlite3
import sys
import urllib.error
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _tegui_data import (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME,
                         ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                         BASELINE_CATEGORIES)

DB = r'D:/WORKLOG-APP/worklog.db'
BAK_PTR = r'D:\WORKLOG-APP\tools\_tegui_backup_path.txt'
with open(BAK_PTR, encoding='ascii') as f:
    BAK = f.read().strip()

live = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
bak.row_factory = sqlite3.Row
problems = []

# ---- 1. 逐表行数：仅 product 应 +36 ---------------------------------------
tables = [t for (t,) in live.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
diff = []
for t in tables:
    n1 = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    n0 = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if n1 != n0:
        diff.append((t, n0, n1))
print('TABLE ROW DELTAS (backup -> live) =', diff)
if diff != [('product', BASELINE_TOTAL, EXPECTED_TOTAL)]:
    problems.append('unexpected table row delta: %r' % (diff,))

# ---- 2. 换查询方式逐字段比对 ----------------------------------------------
got = live.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_id',
                   (CATEGORY_ID,)).fetchall()
by_code = {x['product_code']: x for x in live.execute(
    "SELECT * FROM product WHERE product_code LIKE '050205%' ORDER BY product_code")}
print('cat183 rows =', len(got), '| 050205% rows (second query) =', len(by_code))
if len(got) != 36 or len(by_code) != 36:
    problems.append('row counts wrong: cat=%d prefix=%d' % (len(got), len(by_code)))

NULL_COLS = ('barcode', 'cost_price', 'conversion_rate', 'preset_price')
mismatches = []
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    g = by_code.get(code)
    if g is None:
        mismatches.append((code, 'MISSING'))
        continue
    want = {'product_name': name, 'specification': spec, 'model': model,
            'base_unit': base, 'aux_unit': aux, 'stock_quantity': stock,
            'aux_quantity': auxq}
    for f, w in want.items():
        if g[f] != w:
            mismatches.append((code, f, g[f], w))
    if g['category_id'] != CATEGORY_ID or g['status'] != 1:
        mismatches.append((code, 'category/status', g['category_id'], g['status']))
    for f in NULL_COLS:
        if g[f] is not None:
            mismatches.append((code, f, g[f], 'NULL'))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
if mismatches:
    problems.append('field mismatches: %r' % (mismatches,))

# 空格逐行核对（截图口径：行1/2-28 一处、行29/30 两处、行31-36 零处）
space_bad = []
for r in ROWS:
    want = 2 if r[0] in (29, 30) else 0 if r[0] >= 31 else 1
    g = by_code.get(r[1])
    if g and g['product_name'].count(' ') != want:
        space_bad.append((r[1], g['product_name'], want))
print('SPACE COUNT MISMATCHES =', space_bad)
if space_bad:
    problems.append('space mismatches: %r' % (space_bad,))

print('code order (by product_id) =', [x['product_code'] for x in got])
if [x['product_code'] for x in got] != [r[1] for r in ROWS]:
    problems.append('insertion order differs from screenshot rows')
pairs = [(x['product_name'], x['specification']) for x in got]
print('unique (name,spec) =', len(set(pairs)), '/', len(pairs))
if len(set(pairs)) != len(pairs):
    problems.append('duplicate (name,spec)')

# ---- 3. 约束 / 节点 / 快照影响 -------------------------------------------
integ = live.execute('PRAGMA integrity_check').fetchone()[0]
fk_live = len(list(live.execute('PRAGMA foreign_key_check')))
fk_bak = len(list(bak.execute('PRAGMA foreign_key_check')))
print('integrity =', integ, '| FK violations live/bak =', fk_live, fk_bak)
if integ != 'ok' or fk_live != fk_bak:
    problems.append('integrity/FK changed')
node = live.execute('SELECT id,category_code,category_name,parent_id,level '
                    'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node =', tuple(node), '| categories =',
      live.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
if tuple(node) != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, 59, 4):
    problems.append('node changed')

print('=== TEXT-SNAPSHOT IMPACT ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'task_items', 'ocr_match_event'):
    n = live.execute("SELECT COUNT(*) FROM %s WHERE product_name LIKE '%%片装海绵%%' "
                     "OR product_name LIKE '%%324#%%' OR product_name LIKE '%%329#%%'" % t).fetchone()[0]
    n0 = bak.execute("SELECT COUNT(*) FROM %s WHERE product_name LIKE '%%片装海绵%%' "
                     "OR product_name LIKE '%%324#%%' OR product_name LIKE '%%329#%%'" % t).fetchone()[0]
    print('  %-26s like-rows before=%d after=%d' % (t, n0, n))
    if n != n0:
        problems.append('snapshot %s changed' % t)
# 精确 (name,spec) 命中：历史快照写「2厘324#」无空格，主数据写「2厘 324#」有空格
exact = live.execute("SELECT COUNT(*) FROM shipping_records s JOIN product p "
                     "ON s.product_name=p.product_name AND s.specification=p.specification "
                     "WHERE p.category_id=?", (CATEGORY_ID,)).fetchone()[0]
print('exact (name,spec) matches on shipping_records =', exact,
      '(snapshot "2厘324#" vs product "2厘 324#" -> space differs by design)')
units = live.execute("SELECT COUNT(*) FROM product_units WHERE product_name LIKE '%海绵%' "
                     "OR spec_keyword LIKE '%329%' OR spec_keyword LIKE '%324%'").fetchone()[0]
print('product_units rows matching =', units, '(not modified)')

# ---- 4. 探活 --------------------------------------------------------------
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/', timeout=5) as resp:
        health = 'HTTP %d' % resp.status
except urllib.error.HTTPError as e:
    health = 'HTTP %d (app responding)' % e.code
except Exception as e:
    health = 'UNREACHABLE: %r' % (e,)
print('5050 health =', health)

live.close()
bak.close()
print('=== STATUS ===')
print('COMPLETED   : 36 rows inserted into category 183 (050202 特规海绵), backup', BAK)
print('PARTIAL     :', 'none' if not problems else problems)
print('NOT DONE    : product_units(YPP) 规则、历史快照「2厘324#」空格回填 —— 本次未要求，未改动')
print('PROBLEMS    =', problems)
sys.exit(1 if problems else 0)
