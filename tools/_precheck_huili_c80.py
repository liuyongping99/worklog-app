# -*- coding: utf-8 -*-
"""只读预检：回力胶分类树 / 同级编码规则 / 新建 C料80度 的可行性。"""
import sqlite3

DB = 'worklog.db'
con = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row

print('=== product_categories DDL ===')
print(con.execute("SELECT sql FROM sqlite_master WHERE name='product_categories'").fetchone()[0])

print()
print('=== 名称含「回力胶」的节点 ===')
rows = [dict(r) for r in con.execute(
    'SELECT id, category_code, category_name, parent_id, level, sort_order, status, created_at, updated_at '
    'FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in rows}


def path_of(r):
    parts = []
    cur = r
    while cur:
        parts.append('%s(%s)' % (cur['category_name'], cur['id']))
        cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
    return ' / '.join(reversed(parts))


targets = [r for r in rows if '回力胶' in (r['category_name'] or '')]
for r in targets:
    print(' ', dict(r), '| path =', path_of(r))

print()
print('=== 名称含「80度」或「C料」「B料」「A料」的节点 ===')
for r in rows:
    n = r['category_name'] or ''
    if any(k in n for k in ('80度', 'C料', 'B料', 'A料')):
        print(f"  id={r['id']:>4} code={r['category_code']!s:<10} name={n!s:<16} parent={r['parent_id']:<4} level={r['level']} sort={r['sort_order']} status={r['status']}  path={path_of(r)}")

print()
print('=== 回力胶节点的所有直属子节点 ===')
for t in targets:
    kids = [r for r in rows if r['parent_id'] == t['id']]
    print(f'--- parent id={t["id"]} {t["category_name"]} / code={t["category_code"]} | {len(kids)} children ---')
    for r in sorted(kids, key=lambda x: (x['sort_order'] or 0, x['id'])):
        cnt = con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0]
        print(f"  id={r['id']:>4} code={r['category_code']!s:<10} name={r['category_name']!s:<18} level={r['level']} sort={r['sort_order']} status={r['status']} products={cnt}")

print()
print('=== 同级编码规则（所有 level 与回力胶子节点相同的节点，取前 40）===')
levels = sorted({r['level'] for r in rows if r['parent_id'] in [t['id'] for t in targets]})
print('子节点 level 取值 =', levels)
for r in rows:
    if r['level'] in levels and r['category_code']:
        print(f"  id={r['id']:>4} code={r['category_code']!s:<12} len={len(str(r['category_code']))} parent={r['parent_id']:<4} name={r['category_name']}")

print()
print('=== 是否已存在 C料80度 ===')
print([dict(r) for r in con.execute("SELECT id, category_code, category_name, parent_id FROM product_categories WHERE category_name LIKE '%C料80度%'")])

print()
print('=== 拟用商品编号 02061401..02061405 冲突检查 ===')
codes = ['02061401', '02061402', '02061403', '02061404', '02061405']
for c in codes:
    print(' ', c, [tuple(r) for r in con.execute(
        'SELECT product_id, product_code, product_name, category_id, specification FROM product WHERE product_code=?', (c,))])
print('020614% 前缀已有行数 =', con.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '020614%'").fetchone()[0])
print('0206% 前缀已有行数 =', con.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0206%'").fetchone()[0])

print()
print('=== 计数基线 ===')
print('product_total =', con.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('category_total =', con.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
print('max category id =', con.execute('SELECT MAX(id) FROM product_categories').fetchone()[0])
print('max product id =', con.execute('SELECT MAX(product_id) FROM product').fetchone()[0])
print('integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])
con.close()
