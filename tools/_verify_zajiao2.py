# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：杂胶续页 24 行插入后的全库 diff + 下游命中率。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _zajiao2_data import CATEGORY_ID, ROWS, EXPECTED_TOTAL

LIVE = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261115_191546.db?mode=ro'          # 本次插入前
PREV = 'file:D:/BAK/worklog_20261115_175512.db?mode=ro'          # 上一批全量替换前

live = sqlite3.connect(LIVE, uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK, uri=True)
bak.row_factory = sqlite3.Row
prev = sqlite3.connect(PREV, uri=True)
prev.row_factory = sqlite3.Row


def table_map(con, table):
    return {r[0]: tuple(r) for r in con.execute('SELECT * FROM %s' % table)}


print('=== 1. 双表逐行全字段 diff（备份 vs 现网）===')
new_codes = [r[1] for r in ROWS]
for t in ('product', 'product_categories'):
    a, b = table_map(bak, t), table_map(live, t)
    added = sorted(set(b) - set(a))
    gone = sorted(set(a) - set(b))
    changed = sorted(k for k in (set(a) & set(b)) if a[k] != b[k])
    print('%s: backup=%d live=%d | ADDED=%d | REMOVED=%d | CHANGED=%d'
          % (t, len(a), len(b), len(added), len(gone), len(changed)))
    if t == 'product':
        print('  added ids =', added)
        if gone or changed:
            raise SystemExit('ABORT: unexpected removal/change of existing rows')
        if len(added) != 24 or added != list(range(min(added), min(added) + 24)):
            raise SystemExit('ABORT: new ids not 24 consecutive')
        got_codes = [dict(live.execute('SELECT * FROM product WHERE product_id=?', (i,)).fetchone())
                     ['product_code'] for i in added]
        if sorted(got_codes) != sorted(new_codes):
            raise SystemExit('ABORT: added codes mismatch')
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点 / 编号 / 完整性 ===')
node = dict(live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print('node 26 =', node)
print('0201%% 行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0201%'").fetchone()[0])
print('category_id=26 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                                           (CATEGORY_ID,)).fetchone()[0], '| expected 60')
print('product 总行数 =', live.execute('SELECT COUNT(*) FROM product').fetchone()[0],
      '| expected =', EXPECTED_TOTAL)
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(
    c.startswith(node['category_code']) for c in
    [r[0] for r in live.execute('SELECT product_code FROM product WHERE category_id=?', (CATEGORY_ID,))]))
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))
print('其它分类同名「%杂胶%」商品（未动）=', live.execute(
    "SELECT COUNT(*) FROM product WHERE category_id<>? AND product_name LIKE '%杂胶%'",
    (CATEGORY_ID,)).fetchone()[0], '行 | BACKUP =', bak.execute(
    "SELECT COUNT(*) FROM product WHERE category_id<>? AND product_name LIKE '%杂胶%'",
    (CATEGORY_ID,)).fetchone()[0])

print()
print('=== 3. 关联表行数（备份 vs 现网）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print('  %-26s backup=%-6s live=%-6s %s'
          % (t, a, b, 'OK' if a == b else 'DIFF (运行时数据)'))

print()
print('=== 4. 下游历史单据编号回填（match_code 四级口径复现）===')
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')


def build(con):
    exact, nm = {}, {}
    for p in con.execute('SELECT product_code, product_name, specification FROM product'):
        exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
        nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])
    return exact, nm


def match_code(idx, name, spec):
    exact, nm = idx
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


idx_prev, idx_before, idx_after = build(prev), build(bak), build(live)
for scope, where in [("品名='杂胶'", "product_name='杂胶'"),
                     ("品名 LIKE '%杂胶%'（含环保/7P/磅布等）", "product_name LIKE '%杂胶%'")]:
    print('  ---', scope, '---')
    tot = hp = hb = ha = 0
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, where)))
        p0 = sum(1 for r in rows if match_code(idx_prev, r['product_name'], r['specification']))
        b0 = sum(1 for r in rows if match_code(idx_before, r['product_name'], r['specification']))
        a0 = sum(1 for r in rows if match_code(idx_after, r['product_name'], r['specification']))
        tot += len(rows); hp += p0; hb += b0; ha += a0
        print('    %-26s %3d 行 | 上批替换前 %3d | 本次插入前 %3d | 现在 %3d'
              % (t, len(rows), p0, b0, a0))
    print('    合计 %d 行：上批替换前 %d -> 本次插入前 %d -> 现在 %d（净 +%d），仍未命中 %d'
          % (tot, hp, hb, ha, ha - hb, tot - ha))

print()
print('=== 5. 纯「杂胶」按规格拆分（本次有改善 / 仍未命中的组）===')
groups = {}
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    for r in live.execute("SELECT product_name,specification FROM %s WHERE product_name='杂胶'" % t):
        d = groups.setdefault((r['product_name'], r['specification']), [0, 0, 0])
        d[0] += 1
        d[1] += 1 if match_code(idx_before, *r) else 0
        d[2] += 1 if match_code(idx_after, *r) else 0
improved, lost, still = [], [], []
for k, (tot, b0, a0) in groups.items():
    if a0 > b0:
        improved.append((k[1], tot, b0, a0))
    elif a0 < b0:
        lost.append((k[1], tot, b0, a0))
    elif a0 == 0:
        still.append((k[1], tot))
print('  改善组 =', improved)
print('  变差组 =', lost)
print('  仍未命中组（前 25）=', sorted(still, key=lambda x: x[1] or '')[:25])
print('  仍未命中组数 =', len(still), '，行数 =', sum(x[1] for x in still))

print()
print('=== 6. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('PROBE ERROR =', repr(e))

live.close(); bak.close(); prev.close()
print('\nVERIFY DONE')
