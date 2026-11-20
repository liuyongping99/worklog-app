# -*- coding: utf-8 -*-
"""露华里 节点 只读预检（不写库）：删除清单 / 编号 / 历史单据 / 影响面"""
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


print('=== 1. 名称含「露华里」及相邻分类 ===')
for r in rows:
    n = (r['category_name'] or '').strip()
    if '露华里' in n or n in ('鱼鳞布', '无纺布', '里卡纸', '三文治', '辅料类'):
        print(' ', dict(r), '| path =', path_of(r))
        print('  子节点 =', [(k['id'], k['category_code'], k['category_name'])
                        for k in rows if k['parent_id'] == r['id']])
        print('  直属商品数 =', con.execute(
            'SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== 2. 02 段分类树（code 02xx） ===')
for r in rows:
    if str(r['category_code']).startswith('02') and r['level'] <= 3:
        print(f"  id={r['id']:>4} code={str(r['category_code']):<8} "
              f"name={str(r['category_name']):<20} parent={r['parent_id']:<4} "
              f"level={r['level']} sort={r['sort_order']}")

print()
print('=== 3. 露华里 节点现有商品完整清单（显式 id，供删除断言）===')
cur_rows = q("SELECT product_id, product_code, product_name, specification, model, "
             "base_unit, aux_unit, stock_quantity, aux_quantity, status, created_at "
             "FROM product WHERE category_id IN (SELECT id FROM product_categories "
             "WHERE category_name LIKE '%露华里%') ORDER BY product_id")
print('  count =', len(cur_rows))
for r in cur_rows:
    print('   ', r)
print('  ids =', [r[0] for r in cur_rows])
print('  codes =', [r[1] for r in cur_rows])

print()
print('=== 4. 0203% 编号分布 / 冲突 ===')
print('  0203% 总数 =', q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0203%'")[0][0])
print('  按分类 =', q("SELECT category_id,COUNT(*) FROM product WHERE product_code LIKE '0203%' GROUP BY category_id"))
print('  0203% 全部 =', q("SELECT product_id,product_code,product_name,specification,category_id "
                        "FROM product WHERE product_code LIKE '0203%' ORDER BY product_code"))

print()
print('=== 5. 名称含「露华里」的商品分布（防止误删别处）===')
print('  ', q("SELECT category_id, COUNT(*) FROM product WHERE product_name LIKE '%露华里%' GROUP BY category_id"))
print('  ', q("SELECT product_id,product_code,product_name,specification,category_id FROM product "
             "WHERE product_name LIKE '%露华里%' ORDER BY product_id LIMIT 80"))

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
print('=== 7. 历史单据里「露华里」品名与规格写法 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = q("SELECT product_name, specification, COUNT(*) FROM %s "
           "WHERE product_name LIKE '%%露华里%%' "
           "GROUP BY product_name, specification ORDER BY product_name, specification" % t)
    print(f'  {t}: distinct {len(rs)} 组, 总行数 {sum(r[2] for r in rs if isinstance(r[2], int))}')
    for r in rs[:100]:
        print('    ', r)

print()
print('=== 8. product_units / 入向外键 / 触发器 ===')
print('  product_units 露华里 =', q(
    "SELECT id, product_name, spec_keyword, yards_per_piece, is_usingyardforcounting, allowed_units "
    "FROM product_units WHERE product_name LIKE '%露华里%'"))
print('  其它表引用 product 的外键 =')
for t in [r[0] for r in q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]:
    fks = q('PRAGMA foreign_key_list("%s")' % t)
    hit = [f for f in fks if len(f) > 2 and f[2] == 'product']
    if hit:
        print('   ', t, hit)
print('  product 外键 =', q('PRAGMA foreign_key_list(product)'))
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
con.close()
print('\nDONE')
