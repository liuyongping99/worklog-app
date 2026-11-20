# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：电油 2 条商品插入后的全库 diff + 下游命中率。"""
import sqlite3
import urllib.request

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261115_172145.db?mode=ro'
CATEGORY_ID = 43
EXPECTED_CODES = ['030601', '030602']

live = sqlite3.connect(DB, uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK, uri=True)
bak.row_factory = sqlite3.Row


def table_map(con, table):
    return {r[0]: tuple(r) for r in con.execute('SELECT * FROM %s' % table)}


print('=== 1. 双表逐行全字段 diff（两边统一 tuple）===')
for t in ('product', 'product_categories'):
    a, b = table_map(bak, t), table_map(live, t)
    added = sorted(set(b) - set(a))
    gone = sorted(set(a) - set(b))
    changed = sorted(k for k in (set(a) & set(b)) if a[k] != b[k])
    print(f'{t}: backup={len(a)} live={len(b)} | ADDED={len(added)} {added} '
          f'| REMOVED={gone} | CHANGED={changed}')
    if t == 'product':
        if gone or changed or len(added) != 2:
            raise SystemExit('ABORT: product diff unexpected')
        if added != list(range(min(added), min(added) + 2)):
            raise SystemExit('ABORT: new product ids not consecutive')
        print('  new product_id range =', min(added), '..', max(added))
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点与商品三路交叉验证 ===')
node = live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node 43 =', dict(node))
print('parent 4 =', dict(live.execute(
    'SELECT id, category_code, category_name FROM product_categories WHERE id=4').fetchone()))
print("0306% 行数 =", live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0306%'").fetchone()[0])
print('category_id=43 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
print("product_name='电油' 行数 =", live.execute(
    "SELECT COUNT(*) FROM product WHERE product_name='电油'").fetchone()[0])
codes = [r[0] for r in live.execute(
    'SELECT product_code FROM product WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,))]
print('编号清单 == 030601..030602 =', codes == EXPECTED_CODES, codes)
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(c.startswith(node['category_code']) for c in codes))
print('--- 逐行读回 ---')
for r in live.execute('SELECT product_id,product_code,product_name,specification,model,'
                      'base_unit,aux_unit,stock_quantity,aux_quantity,status FROM product '
                      'WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,)):
    print(' ', tuple(r))
print('规格「120# 20kg」字节 =', [hex(ord(ch)) for ch in live.execute(
    "SELECT specification FROM product WHERE product_code='030602'").fetchone()[0]])
print('第2行库存/辅助数量 NULL =', tuple(live.execute(
    "SELECT stock_quantity IS NULL, aux_quantity IS NULL FROM product WHERE product_code='030602'").fetchone()))

print()
print('=== 3. 关联 / 完整性 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF (运行时数据)"}')
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))
print('product_units 电油 =', [tuple(r) for r in live.execute(
    "SELECT id, product_name, yards_per_piece, is_usingyardforcounting FROM product_units "
    "WHERE product_name LIKE '%电油%'")])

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


idx_before, idx_after = build(bak), build(live)
WHERE = "product_name='电油'"
print('--- 按规格拆分：插入前 vs 插入后 ---')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, WHERE)))
    groups = {}
    for r in rows:
        k = r['specification']
        d = groups.setdefault(k, [0, 0, 0])
        d[0] += 1
        d[1] += 1 if match_code(idx_before, r['product_name'], k) else 0
        d[2] += 1 if match_code(idx_after, r['product_name'], k) else 0
    print(' ', t, '总行数', len(rows))
    for k in sorted(groups, key=lambda x: (x is None, x or '')):
        tot, b0, a0 = groups[k]
        print(f'    spec={k!r:<16} 行数={tot:<3} 插入前命中={b0:<3} 插入后命中={a0:<3} '
              f'{"<= 本次改善" if a0 > b0 else ("<= 仍未命中" if a0 == 0 else "")}')

tot = hit_b = hit_a = 0
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, WHERE)))
    tot += len(rows)
    hit_b += sum(1 for r in rows if match_code(idx_before, r['product_name'], r['specification']))
    hit_a += sum(1 for r in rows if match_code(idx_after, r['product_name'], r['specification']))
print(f'合计 {tot} 行：插入前命中 {hit_b}，插入后命中 {hit_a}，仍未命中 {tot - hit_a}')

print()
print('=== 5. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('PROBE ERROR =', repr(e))

live.close()
bak.close()
print('\nDONE')
