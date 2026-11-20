# -*- coding: utf-8 -*-
"""电油 节点 / 0306xx 编号 只读预检（不写库）"""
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


print('=== 1. 名称含「电油」或相邻节点的分类 ===')
for r in rows:
    n = (r['category_name'] or '').strip()
    if '电油' in n or n in ('万能胶', '粉胶', '接枝胶', '白胶', '伟明', '衣车油', '上水水', '胶粘类'):
        print(' ', dict(r), '| path =', path_of(r))
        print('  子节点 =', [(k['id'], k['category_code'], k['category_name'])
                        for k in rows if k['parent_id'] == r['id']])
        print('  直属商品数 =', con.execute(
            'SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== 2. 03 段分类树（胶粘类 parent=4, code 03xx） ===')
for r in rows:
    if str(r['category_code']).startswith('03') and r['level'] <= 3:
        print(f"  id={r['id']:>4} code={str(r['category_code']):<8} "
              f"name={str(r['category_name']):<20} parent={r['parent_id']:<4} "
              f"level={r['level']} sort={r['sort_order']}")

print()
print('=== 3. 目标编号 030601..030609 冲突 ===')
for i in range(1, 10):
    c = '0306%02d' % i
    hit = q('SELECT product_id, product_code, product_name, specification, category_id '
            'FROM product WHERE product_code=?', (c,))
    print(' ', c, hit if hit else 'OK(空)')
print('  0306% 现有商品数 =', q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0306%'")[0][0])
print('  0306% 按分类 =', q("SELECT category_id,COUNT(*) FROM product WHERE product_code LIKE '0306%' GROUP BY category_id"))
print('  0305 / 0307 段样例 =', q("SELECT product_code,product_name,specification,category_id FROM product "
                                 "WHERE product_code LIKE '0305%' OR product_code LIKE '0307%' "
                                 "ORDER BY product_code LIMIT 20"))

print()
print('=== 4. 计数基线 ===')
for t in ['product', 'product_categories', 'shipping_records', 'inbound_records',
          'loading_order_records', 'product_units', 'voice_phrase_mapping',
          'category_prompts', 'shipping_images', 'placement_marks', 'loading_order_images']:
    print(f'  {t}:', q('SELECT COUNT(*) FROM %s' % t)[0])
print('  全表编号唯一性 =', q('SELECT COUNT(*), COUNT(DISTINCT product_code) FROM product')[0])
print('  max product_id =', q('SELECT MAX(product_id) FROM product')[0])
print('  integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])
print('  foreign_key_check =', q('PRAGMA foreign_key_check'))

print()
print('=== 5. 历史单据里「电油」品名与规格写法 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = q("SELECT product_name, specification, COUNT(*) FROM %s "
           "WHERE product_name LIKE '%%电油%%' "
           "GROUP BY product_name, specification ORDER BY product_name, specification" % t)
    print(f'  {t}: distinct {len(rs)} 组, 总行数 {sum(r[2] for r in rs if isinstance(r[2], int))}')
    for r in rs[:80]:
        print('    ', r)

print()
print('=== 5b. 历史单据里规格含 120# 的写法（不限品名）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = q("SELECT product_name, specification, COUNT(*) FROM %s "
           "WHERE specification LIKE '%%120#%%' "
           "GROUP BY product_name, specification ORDER BY product_name, specification" % t)
    print(f'  {t}: distinct {len(rs)} 组')
    for r in rs[:60]:
        print('    ', r)

print()
print('=== 6. product_units 相关配置 ===')
print('  ', q("SELECT id, product_name, spec_keyword, yards_per_piece, is_usingyardforcounting, allowed_units "
             "FROM product_units WHERE product_name LIKE '%电油%'"))

print()
print('=== 7. 名称含「电油」的商品分布（按分类） ===')
print('  ', q("SELECT category_id, COUNT(*) FROM product WHERE product_name LIKE '%电油%' GROUP BY category_id"))
print('  ', q("SELECT product_id,product_code,product_name,specification,model,category_id FROM product "
             "WHERE product_name LIKE '%电油%' LIMIT 30"))

print()
print('=== 8. 入向外键 / 触发器 / 视图 ===')
print('  product 外键 =', q('PRAGMA foreign_key_list(product)'))
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
print('  views =', q("SELECT name FROM sqlite_master WHERE type='view'"))
con.close()
print('\nDONE')
