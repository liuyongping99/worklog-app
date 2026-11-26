# -*- coding: utf-8 -*-
"""卷装海绵329（加密）独立复核：换进程 + 换查询方式逐字段读回，
对比 WAL 备份逐表行数、约束、文本快照影响面，并探活 5050。
"""
import os
import sqlite3
import sys
import urllib.error
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _haimian329_data import (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME,
                             ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                             BASELINE_CATEGORIES)

DB = r'D:/WORKLOG-APP/worklog.db'
BAK_PTR = r'D:\WORKLOG-APP\tools\_haimian329_backup_path.txt'
with open(BAK_PTR, encoding='ascii') as f:
    BAK = f.read().strip()

live = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)
bak.row_factory = sqlite3.Row

problems = []

# ---- 1. 逐表行数：仅 product 应 +21 ---------------------------------------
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

# ---- 2. 换查询方式读回：按 category_id 全量，不按编号 IN ------------------
got = live.execute('SELECT * FROM product WHERE category_id=? ORDER BY product_id',
                   (CATEGORY_ID,)).fetchall()
print('cat179 rows =', len(got))
if len(got) != 21:
    problems.append('cat179 row count %d != 21' % len(got))

# 按编号排序的第二种查询
by_code = {x['product_code']: x for x in live.execute(
    "SELECT * FROM product WHERE product_code LIKE '050201%' ORDER BY product_code")}
print('050201% rows (second query) =', len(by_code))
if len(by_code) != 21:
    problems.append('code-prefix row count %d != 21' % len(by_code))

NULL_COLS = ('barcode', 'cost_price', 'conversion_rate', 'preset_price')
FIELD_MAP = [('product_name', 2), ('specification', 3), ('model', 4),
             ('base_unit', 5), ('aux_unit', 6), ('stock_quantity', 7),
             ('aux_quantity', 8)]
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
    for f, _ in FIELD_MAP:
        if g[f] != want[f]:
            mismatches.append((code, f, g[f], want[f]))
    if g['category_id'] != CATEGORY_ID or g['status'] != 1:
        mismatches.append((code, 'category_id/status', g['category_id'], g['status']))
    for f in NULL_COLS:
        if g[f] is not None:
            mismatches.append((code, f, g[f], 'NULL'))
print('FIELD-BY-FIELD MISMATCHES =', mismatches)
if mismatches:
    problems.append('field mismatches: %r' % (mismatches,))

# product_id 顺序 = 截图行顺序（写入顺序证据）
print('product_id order =', [x['product_id'] for x in got])
print('code order (by product_id) =', [x['product_code'] for x in got])
if [x['product_code'] for x in got] != [r[1] for r in ROWS]:
    problems.append('insertion order differs from screenshot row order')

# 小数库存真实落库类型
for code in ('05020104', '05020118'):
    v = by_code[code]['stock_quantity']
    print('decimal stock %s =' % code, repr(v), type(v).__name__)
    if abs(float(v) - (414.5 if code == '05020104' else 12.5)) > 1e-9:
        problems.append('decimal stock wrong: %s=%r' % (code, v))

# (name, spec) 唯一
pairs = [(x['product_name'], x['specification']) for x in got]
print('unique (name,spec) pairs =', len(set(pairs)), '/', len(pairs))
if len(set(pairs)) != len(pairs):
    problems.append('duplicate (name,spec) in new rows')

# ---- 3. 约束 / 节点 / 影响面 ----------------------------------------------
print('integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('fk_violations live/bak =',
      len(list(live.execute('PRAGMA foreign_key_check'))),
      len(list(bak.execute('PRAGMA foreign_key_check'))))
if live.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
    problems.append('integrity_check not ok')
if len(list(live.execute('PRAGMA foreign_key_check'))) != len(
        list(bak.execute('PRAGMA foreign_key_check'))):
    problems.append('new FK violations introduced')
node = live.execute('SELECT id,category_code,category_name,parent_id,level '
                    'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node =', tuple(node), '| categories total =',
      live.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
if tuple(node) != (CATEGORY_ID, CATEGORY_CODE, CATEGORY_NAME, 59, 4):
    problems.append('category node changed')
if live.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0] != BASELINE_CATEGORIES:
    problems.append('category table row count changed')

SNAP_TABLES = ('shipping_records', 'inbound_records', 'loading_order_records',
               'task_items', 'ocr_match_event')
print('=== TEXT-SNAPSHOT IMPACT ===')
for t in SNAP_TABLES:
    n = live.execute("SELECT COUNT(*) FROM %s WHERE product_name='海绵'" % t).fetchone()[0]
    n0 = bak.execute("SELECT COUNT(*) FROM %s WHERE product_name='海绵'" % t).fetchone()[0]
    print('  %-26s product_name=海绵 : before=%d after=%d' % (t, n0, n))
    if n != n0:
        problems.append('snapshot rows changed in %s' % t)

units = live.execute("SELECT COUNT(*) FROM product_units WHERE product_name LIKE '%海绵%' "
                     "OR spec_keyword LIKE '%海绵%'").fetchone()[0]
print('product_units rows mentioning 海绵 =', units, '(not modified by this batch)')

# ---- 4. 5050 探活 ---------------------------------------------------------
try:
    req = urllib.request.Request('http://127.0.0.1:5050/', method='GET')
    with urllib.request.urlopen(req, timeout=5) as resp:
        health = 'HTTP %d' % resp.status
except urllib.error.HTTPError as e:
    health = 'HTTP %d (app responding)' % e.code
except Exception as e:
    health = 'UNREACHABLE: %r' % (e,)
print('5050 health =', health)

live.close()
bak.close()
print('=== STATUS ===')
print('COMPLETED   : 21 rows inserted into category 179 (050201), backup %s' % BAK)
print('PARTIAL     : %s' % ('none' if not problems else problems))
print('NOT DONE    : product_units(YPP) 规则、分类名半角化、历史文本快照回填 —— 本次未要求，未改动')
print('PROBLEMS    =', problems)
sys.exit(1 if problems else 0)
