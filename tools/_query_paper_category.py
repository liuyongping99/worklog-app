# -*- coding: utf-8 -*-
"""一次性只读查询：纸类产品 -> 腊光纸 节点及其商品数。"""
import sqlite3

conn = sqlite3.connect('worklog.db')
conn.row_factory = sqlite3.Row

rows = list(conn.execute('SELECT id, category_code, category_name, parent_id, level, status FROM product_categories ORDER BY id'))
by_id = {r['id']: r for r in rows}


def path_of(node):
    parts = []
    cur = node
    while cur is not None:
        parts.append(f"{cur['category_name']}({cur['id']})")
        cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
    return ' / '.join(reversed(parts))


print('=== 名称含「纸」或「腊/蜡」的分类节点 ===')
for r in rows:
    n = r['category_name'] or ''
    if any(k in n for k in ('纸', '腊', '蜡')):
        print(f"id={r['id']:>4} code={r['category_code']!s:<12} level={r['level']} parent={r['parent_id']} status={r['status']}  path={path_of(r)}")

print()
print('=== 相关节点下的直属商品数 ===')
for r in rows:
    n = r['category_name'] or ''
    if any(k in n for k in ('纸', '腊', '蜡')):
        cnt = conn.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0]
        if cnt:
            print(f"id={r['id']:>4} {path_of(r)} -> {cnt} 条")

print()
print('=== 腊/蜡 光纸 节点下的商品明细 ===')
targets = [r for r in rows if ('腊' in (r['category_name'] or '')) or ('蜡' in (r['category_name'] or ''))]
for t in targets:
    print(f"--- 节点 id={t['id']} {path_of(t)} ---")
    items = list(conn.execute(
        'SELECT product_id, product_code, product_name, specification, base_unit, stock_quantity, status '
        'FROM product WHERE category_id=? ORDER BY product_code, product_id', (t['id'],)))
    for i, it in enumerate(items, 1):
        print(f"{i:>3}. id={it['product_id']:<6} code={it['product_code']!s:<14} name={it['product_name']!s:<22} spec={it['specification']!s:<18} unit={it['base_unit']!s:<6} stock={it['stock_quantity']} status={it['status']}")
    print(f"小计：{len(items)} 条")
    kids = [r for r in rows if r['parent_id'] == t['id']]
    print(f"子节点：{[(r['id'], r['category_name']) for r in kids]}")

print()
print('=== 口径复核：全库名称含「光纸」的商品按分类分布 ===')
for r in conn.execute(
        "SELECT p.category_id, c.category_name, COUNT(*) AS cnt, GROUP_CONCAT(DISTINCT p.product_name) AS names "
        "FROM product p LEFT JOIN product_categories c ON c.id=p.category_id "
        "WHERE p.product_name LIKE '%光纸%' GROUP BY p.category_id ORDER BY p.category_id"):
    print(f"category_id={r['category_id']} {r['category_name']} -> {r['cnt']} 条；名称：{r['names']}")

print()
print('=== 腊光纸(18) 按商品名去重 ===')
for r in conn.execute('SELECT product_name, COUNT(*) AS cnt FROM product WHERE category_id=18 GROUP BY product_name'):
    print(f"{r['product_name']} -> {r['cnt']} 个规格")

conn.close()
