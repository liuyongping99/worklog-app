# -*- coding: utf-8 -*-
"""只读预检：牛津布分类节点是否存在 / 编号 070701..070708 冲突 / 编码规则。"""
import sqlite3

DB = 'worklog.db'
con = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
rows = [dict(r) for r in con.execute(
    'SELECT id, category_code, category_name, parent_id, level, sort_order, status '
    'FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in rows}


def path_of(r):
    parts = []
    cur = r
    while cur:
        parts.append('%s(%s)' % (cur['category_name'], cur['id']))
        cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
    return ' / '.join(reversed(parts))


print('=== 名称含「牛津」的节点 ===')
found = [r for r in rows if '牛津' in (r['category_name'] or '')]
for r in found:
    print(' ', dict(r), '| path =', path_of(r))
    kids = [k for k in rows if k['parent_id'] == r['id']]
    print('  子节点 =', [(k['id'], k['category_code'], k['category_name']) for k in kids])
    print('  直属商品数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== code 以 0707 开头 / 等于 0707 的节点 ===')
for r in rows:
    if str(r['category_code']).startswith('0707'):
        print(' ', dict(r), '| path =', path_of(r))
        print('  直属商品数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== 编号 070701..070708 冲突 ===')
codes = ['07070%d' % i for i in range(1, 9)]
for c in codes:
    print(' ', c, [tuple(x) for x in con.execute(
        'SELECT product_id, product_code, product_name, category_id FROM product WHERE product_code=?', (c,))])
print('0707% 前缀行数 =', con.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0707%'").fetchone()[0])

print()
print('=== 名称含「牛津布」的商品（其它分类下是否已有）===')
for x in con.execute("SELECT product_id, product_code, product_name, category_id, specification "
                     "FROM product WHERE product_name LIKE '%牛津布%' LIMIT 20"):
    print(' ', tuple(x))
print('总数 =', con.execute("SELECT COUNT(*) FROM product WHERE product_name LIKE '%牛津布%'").fetchone()[0])

print()
print('=== 07 段分类树（level 2/3，父链）===')
for r in rows:
    if str(r['category_code']).startswith('07') and r['level'] <= 3:
        print(f"  id={r['id']:>4} code={r['category_code']!s:<8} name={r['category_name']!s:<14} parent={r['parent_id']:<4} level={r['level']} sort={r['sort_order']} | {path_of(r)}")

print()
print('=== 计数基线 ===')
print('product_total =', con.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('category_total =', con.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
print('max category id =', con.execute('SELECT MAX(id) FROM product_categories').fetchone()[0])
print('integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])

print()
print('=== 历史单据中「牛津布底纯胶」的规格写法（用于口径比对）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    print(' ', t, [tuple(x) for x in con.execute(
        "SELECT specification, COUNT(*) FROM %s WHERE product_name LIKE '%%牛津布%%' "
        "GROUP BY specification ORDER BY specification" % t)])
print('product_units 含「牛津」 =', [tuple(x) for x in con.execute(
    "SELECT id, product_name, spec_keyword, yards_per_piece, is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE '%牛津%'")])
con.close()
