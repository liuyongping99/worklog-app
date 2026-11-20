# -*- coding: utf-8 -*-
"""杂胶 节点 只读预检（不写库）：删除清单 / 编号 / 历史单据 / 影响面"""
import sqlite3

DB = 'worklog.db'
con = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
rows = [dict(r) for r in con.execute('SELECT * FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in rows}


def path_of(r):
    parts = []
    cur = r
    while cur:
        parts.append('%s(%s)' % (cur['category_name'], cur['id']))
        cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
    return ' / '.join(reversed(parts))


def q(sql, args=()):
    try:
        return [tuple(r) for r in con.execute(sql, args)]
    except Exception as e:
        return [('ERR', str(e))]


print('=== 1. 名称含「杂胶」及相邻分类 ===')
for r in rows:
    n = (r['category_name'] or '').strip()
    if '杂胶' in n or n in ('辅料类', '三文治', '露华里', 'A级杂胶'):
        print(' ', dict(r), '| path =', path_of(r))
        print('  子节点 =', [(k['id'], k['category_code'], k['category_name'])
                        for k in rows if k['parent_id'] == r['id']])
        print('  直属商品数 =', con.execute(
            'SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== 2. 02 段分类树 ===')
for r in rows:
    if str(r['category_code']).startswith('02') and r['level'] <= 3:
        print(f"  id={r['id']:>4} code={str(r['category_code']):<8} "
              f"name={str(r['category_name']):<20} parent={r['parent_id']:<4} "
              f"level={r['level']} sort={r['sort_order']}")

print()
print('=== 3. 杂胶 节点(id=26)现有商品完整清单（显式 id，供删除断言）===')
# 注意：不能用 category_name LIKE '%杂胶%' —— 会误并入 A级杂胶 / 7P环保杂胶 /
# 7P环保磅布杂胶 / 磅布杂胶 / 水刺布杂胶 等 5 个节点（共 111 行）。
cur_rows = q("SELECT product_id, product_code, product_name, specification, model, "
             "base_unit, aux_unit, stock_quantity, aux_quantity, status "
             "FROM product WHERE category_id=26 ORDER BY product_id")
print('  count =', len(cur_rows))
for r in cur_rows:
    print('   ', r)
print('  ids =', [r[0] for r in cur_rows])
print('  codes =', [r[1] for r in cur_rows])

print()
print('=== 4. 0201% 编号分布 / 冲突 ===')
print('  0201% 总数 =', q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0201%'")[0][0])
print('  按分类 =', q("SELECT category_id,COUNT(*) FROM product WHERE product_code LIKE '0201%' GROUP BY category_id"))

print()
print('=== 5. 名称含「杂胶」的商品分布（防止误删别处）===')
print('  ', q("SELECT category_id, COUNT(*) FROM product WHERE product_name LIKE '%杂胶%' GROUP BY category_id"))
print('  ', q("SELECT product_id,product_code,product_name,specification,category_id FROM product "
             "WHERE product_name LIKE '%杂胶%' ORDER BY product_id LIMIT 100"))

print()
print('=== 6. 计数基线 ===')
for t in ['product', 'product_categories', 'shipping_records', 'inbound_records',
          'loading_order_records', 'product_units', 'voice_phrase_mapping',
          'category_prompts', 'shipping_images', 'placement_marks', 'loading_order_images']:
    print(f'  {t}:', q('SELECT COUNT(*) FROM %s' % t)[0])
print('  全表编号唯一性 =', q('SELECT COUNT(*), COUNT(DISTINCT product_code) FROM product')[0])
print('  max product_id =', q('SELECT MAX(product_id) FROM product')[0])
print('  integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])
print('  foreign_key_check =', q('PRAGMA foreign_key_check'))

print()
print('=== 7. 历史单据里「杂胶」品名与规格写法 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = q("SELECT product_name, specification, COUNT(*) FROM %s "
           "WHERE product_name LIKE '%%杂胶%%' "
           "GROUP BY product_name, specification ORDER BY product_name, specification" % t)
    print(f'  {t}: distinct {len(rs)} 组, 总行数 {sum(r[2] for r in rs if isinstance(r[2], int))}')
    for r in rs[:120]:
        print('    ', r)

print()
print('=== 8. product_units / 入向外键 / 触发器 ===')
print('  product_units 杂胶 =', q(
    "SELECT id, product_name, spec_keyword, yards_per_piece, is_usingyardforcounting, allowed_units "
    "FROM product_units WHERE product_name LIKE '%杂胶%'"))
print('  其它表引用 product 的外键 =')
for t in [r[0] for r in q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]:
    fks = q('PRAGMA foreign_key_list("%s")' % t)
    hit = [f for f in fks if len(f) > 2 and f[2] == 'product']
    if hit:
        print('   ', t, hit)
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
con.close()
print('\nDONE')
