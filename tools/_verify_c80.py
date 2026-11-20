# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：新建 C料80度 分类 + 5 条商品的双表 diff。"""
import sqlite3
import urllib.request

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261114_1808.db?mode=ro'

live = sqlite3.connect(DB, uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK, uri=True)
bak.row_factory = sqlite3.Row


def table_map(con, table, key):
    return {r[0]: tuple(r) for r in con.execute('SELECT * FROM %s' % table)}


print('=== 1. 双表逐行全字段 diff（两边统一 tuple）===')
for t in ('product', 'product_categories'):
    a, b = table_map(bak, t, 'id'), table_map(live, t, 'id')
    added = sorted(set(b) - set(a))
    gone = sorted(set(a) - set(b))
    changed = sorted(k for k in (set(a) & set(b)) if a[k] != b[k])
    print(f'{t}: backup={len(a)} live={len(b)} | ADDED={added} | REMOVED={gone} | CHANGED={changed}')
    if t == 'product' and (len(added) != 5 or gone or changed):
        raise SystemExit('ABORT: product diff unexpected')
    if t == 'product_categories' and (len(added) != 1 or gone or changed):
        raise SystemExit('ABORT: category diff unexpected')

print()
print('=== 2. 新分类节点三路交叉验证 ===')
node = live.execute("SELECT * FROM product_categories WHERE category_name='C料80度'").fetchone()
print('by name  =', dict(node) if node else None)
print('by code  =', dict(live.execute("SELECT * FROM product_categories WHERE category_code='020514'").fetchone()))
print('by id    =', dict(live.execute('SELECT * FROM product_categories WHERE id=206').fetchone()))
parent = live.execute('SELECT id, category_code, category_name, level FROM product_categories WHERE id=?',
                      (node['parent_id'],)).fetchone()
print('parent   =', dict(parent))
kids = list(live.execute('SELECT id, category_code, category_name, sort_order FROM product_categories '
                         'WHERE parent_id=? ORDER BY sort_order', (parent['id'],)))
print(f'回力胶 子节点数 = {len(kids)}，最后 3 个 =', [tuple(r) for r in kids[-3:]])
print('同级 code 唯一 =', len({r['category_code'] for r in kids}) == len(kids))
print('同级 sort 唯一 =', len({r['sort_order'] for r in kids}) == len(kids))

print()
print('=== 3. 5 条商品三路交叉验证 ===')
print('020514% 行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '020514%'").fetchone()[0])
print('category_id=206 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=206').fetchone()[0])
print('名称含「回力胶80度」行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_name LIKE '%回力胶80度%'").fetchone()[0])
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(r[0].startswith(node['category_code']) for r in
      live.execute('SELECT product_code FROM product WHERE category_id=206')))

print()
print('=== 4. 关联 / 完整性 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF"}')
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))
print('product_units 里含「回力胶80度」/「C黑」 =', [tuple(r) for r in live.execute(
    "SELECT id, product_name, yards_per_piece, is_usingyardforcounting FROM product_units "
    "WHERE product_name LIKE '%回力胶80度%' OR product_name LIKE '%C黑%'")])

print()
print('=== 5. 下游历史单据命中率（match_code 四级口径复现）===')
prods = list(live.execute('SELECT product_code, product_name, specification FROM product'))
exact, nm = {}, {}
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')
for p in prods:
    exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
    nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])


def match_code(name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute("SELECT id, product_name, specification FROM %s "
                             "WHERE product_name LIKE '%%回力胶80度%%'" % t))
    hits = [match_code(r['product_name'], r['specification']) for r in rows]
    print(f'  {t}: {len(rows)} 行，命中 {sum(1 for h in hits if h)} 行',
          [tuple(r) + (h,) for r, h in zip(rows, hits)][:5])
    miss = [(tuple(r), h) for r, h in zip(rows, hits) if not h]
    print('    未命中明细 =', [m[0][2] for m in miss])

print()
print('=== 5b. 该品名历史规格分布（截图只覆盖 5 个规格）===')
for t in ('shipping_records', 'inbound_records'):
    print(' ', t, [tuple(r) for r in live.execute(
        "SELECT specification, COUNT(*) FROM %s WHERE product_name LIKE '%%回力胶80度%%' "
        "GROUP BY specification ORDER BY specification" % t)])

print()
print('=== 6. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('PROBE ERROR =', repr(e))

live.close()
bak.close()
