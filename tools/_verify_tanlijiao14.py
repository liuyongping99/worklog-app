# -*- coding: utf-8 -*-
"""独立进程复核：弹力胶1.4 全量同步（备份 vs 生产 双表逐行全字段 diff）"""
import os
import sqlite3
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tanlijiao14_data import (ROWS, self_check, CATEGORY_ID, CATEGORY_NAME,
                               CATEGORY_CODE, EXISTING_CODES, NEW_CODES)

DB = r'D:/WORKLOG-APP/worklog.db'
BAK = r'D:/BAK/worklog_20261115_145833.db'

assert os.path.exists(BAK), 'backup missing: ' + BAK
self_check()

live = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
bak = sqlite3.connect('file:' + BAK + '?mode=ro', uri=True)

TABLES = ['product', 'product_categories', 'shipping_records', 'inbound_records',
          'loading_order_records', 'product_units', 'voice_phrase_mapping',
          'category_prompts', 'shipping_images', 'placement_marks',
          'loading_order_images']

print('=== 1. 行数：备份 -> 生产 ===')
counts = {}
for t in TABLES:
    a = bak.execute('SELECT COUNT(*) FROM %s' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM %s' % t).fetchone()[0]
    counts[t] = (a, b)
    print('  %-24s %6d -> %6d  %s' % (t, a, b, '' if a == b else '  <== CHANGED'))

print()
print('=== 2. product / product_categories 逐行全字段 diff ===')
cols = [r[1] for r in bak.execute('PRAGMA table_info(product)')]
sql = 'SELECT %s FROM product' % ','.join(cols)


def load(con, query):
    return {r[0]: tuple(r) for r in con.execute(query)}


bp = load(bak, sql)
lp = load(live, sql)
added = sorted(set(lp) - set(bp))
deleted = sorted(set(bp) - set(lp))
changed = sorted(k for k in set(bp) & set(lp) if bp[k] != lp[k])
print('  product: %d -> %d | added=%d deleted=%d changed=%d' %
      (len(bp), len(lp), len(added), len(deleted), len(changed)))
print('  added ids   =', added)
print('  deleted ids =', deleted)
print('  changed ids =', changed)

cat_cols = [r[1] for r in bak.execute('PRAGMA table_info(product_categories)')]
bc = load(bak, 'SELECT %s FROM product_categories' % ','.join(cat_cols))
lc = load(live, 'SELECT %s FROM product_categories' % ','.join(cat_cols))
print('  product_categories: %d -> %d | added=%s deleted=%s changed=%s' %
      (len(bc), len(lc), sorted(set(lc) - set(bc)), sorted(set(bc) - set(lc)),
       sorted(k for k in set(bc) & set(lc) if bc[k] != lc[k])))

ALLOWED = {'product_name', 'specification', 'model', 'base_unit', 'aux_unit',
           'stock_quantity', 'aux_quantity'}
by_code = {r[1]: r for r in ROWS}
print()
print('=== 3. 列级断言：27 条改动只允许 7 个截图可见字段 ===')
violations = []
for pid in changed:
    old, new = dict(zip(cols, bp[pid])), dict(zip(cols, lp[pid]))
    diff_cols = {c for c in cols if old[c] != new[c]}
    if not diff_cols <= ALLOWED:
        violations.append((pid, 'unexpected columns', sorted(diff_cols - ALLOWED)))
    code = new['product_code']
    if code not in by_code:
        violations.append((pid, 'code not in checklist', code))
        continue
    r = by_code[code]
    want = {'product_name': r[2], 'specification': r[3], 'model': r[4],
            'base_unit': r[5], 'aux_unit': r[6], 'aux_quantity': r[8]}
    for f, w in want.items():
        if new[f] != w:
            violations.append((pid, f, new[f], w))
    if r[7] is None:
        if new['stock_quantity'] is not None:
            violations.append((pid, 'stock_quantity', new['stock_quantity'], None))
    elif new['stock_quantity'] is None or abs(new['stock_quantity'] - r[7]) > 1e-6:
        violations.append((pid, 'stock_quantity', new['stock_quantity'], r[7]))
print('  changed id set == 27 existing ids ?',
      [lp[i][cols.index('product_code')] for i in changed] and
      sorted(lp[i][cols.index('product_code')] for i in changed) == sorted(EXISTING_CODES))
print('  VIOLATIONS =', violations)

print()
print('=== 4. 新增 9 条逐字段核对 ===')
new_viol = []
for pid in added:
    row = dict(zip(cols, lp[pid]))
    code = row['product_code']
    if code not in NEW_CODES or code not in by_code:
        new_viol.append((pid, 'unexpected code', code))
        continue
    r = by_code[code]
    expect = {'product_code': r[1], 'product_name': r[2], 'category_id': CATEGORY_ID,
              'specification': r[3], 'model': r[4], 'base_unit': r[5],
              'aux_unit': r[6], 'aux_quantity': r[8], 'status': 1,
              'barcode': None, 'cost_price': None, 'conversion_rate': None,
              'preset_price': None, 'weight_category_id': None}
    for f, w in expect.items():
        if row[f] != w:
            new_viol.append((pid, f, row[f], w))
    if r[7] is None:
        if row['stock_quantity'] is not None:
            new_viol.append((pid, 'stock_quantity', row['stock_quantity'], None))
    elif row['stock_quantity'] is None or abs(row['stock_quantity'] - r[7]) > 1e-6:
        new_viol.append((pid, 'stock_quantity', row['stock_quantity'], r[7]))
print('  added codes =', sorted(lp[i][cols.index('product_code')] for i in added))
print('  NEW ROWS VIOLATIONS =', new_viol)

print()
print('=== 5. 三路查节点与商品 ===')
print('  node =', tuple(live.execute(
    'SELECT id, category_name, category_code, parent_id, level, sort_order, status '
    'FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()))
print('  cat138 count =', live.execute(
    'SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
print('  020601% count =', live.execute(
    "SELECT COUNT(*) FROM product WHERE product_code LIKE '020601%'").fetchone()[0])
print('  cat138 & 020601% =', live.execute(
    "SELECT COUNT(*) FROM product WHERE category_id=? AND product_code LIKE '020601%'",
    (CATEGORY_ID,)).fetchone()[0])
print('  product_code unique =', tuple(live.execute(
    'SELECT COUNT(*), COUNT(DISTINCT product_code) FROM product').fetchone()))
print('  missing 02060134 =', live.execute(
    "SELECT COUNT(*) FROM product WHERE product_code='02060134'").fetchone()[0])
print('  integrity =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('  fk violations =', len(list(live.execute('PRAGMA foreign_key_check'))))


# --- 6. 历史单据回填命中率：before(备份) -> after(生产) ---
def norm(s):
    return (s or '').replace(' ', '').replace('\u3000', '')


def build(con):
    exact, nm = {}, {}
    for code, name, spec in con.execute(
            'SELECT product_code, product_name, specification FROM product'):
        exact.setdefault((name, spec or ''), code)
        nm.setdefault((norm(name), spec or ''), code)
    return exact, nm


def match(lk, name, spec):
    e, n = lk
    return (e.get((name, spec)) or e.get((name, ''))
            or n.get((norm(name), spec)) or n.get((norm(name), '')) or '')


lb, la = build(bak), build(live)
print()
print('=== 7. 历史单据「弹力胶」编号回填命中率 before -> after ===')
lost_total = 0
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    recs = [tuple(x) for x in live.execute(
        "SELECT product_name, specification FROM %s WHERE product_name LIKE '%%弹力胶%%'" % t)]
    b = sum(1 for n, s in recs if match(lb, n or '', s or ''))
    a = sum(1 for n, s in recs if match(la, n or '', s or ''))
    lost, gained = {}, {}
    for n, s in recs:
        cb, ca = match(lb, n or '', s or ''), match(la, n or '', s or '')
        if cb and not ca:
            lost[(n, s, cb)] = lost.get((n, s, cb), 0) + 1
        if not cb and ca:
            gained[(n, s, ca)] = gained.get((n, s, ca), 0) + 1
    lost_total += sum(lost.values())
    print('  %-24s total=%3d  before=%3d  after=%3d  (新丢失 %d / 新命中 %d)' %
          (t, len(recs), b, a, sum(lost.values()), sum(gained.values())))
    if lost:
        print('     丢失明细:', lost)
    if gained:
        print('     新命中明细:', gained)

print()
print('=== 8. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/', timeout=5) as resp:
        print('  GET / ->', resp.status)
except Exception as e:
    print('  GET / -> ERROR', repr(e))

live.close()
bak.close()
ok = (not deleted and len(added) == 9 and len(changed) == 27 and
      bc == lc and not violations and not new_viol and counts['product'] == (1407, 1416)
      and counts['product_categories'] == (206, 206))
print()
print('OVERALL =', 'PASS' if ok else 'FAIL')
print('ROLLBACK COPY =', BAK)
