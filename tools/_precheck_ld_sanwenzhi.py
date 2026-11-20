# -*- coding: utf-8 -*-
"""LD特软三文治 节点 / 0706xx 编号 只读预检（不写库）"""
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


print('=== 1. 名称含「三文治」「LD」「特软」的分类节点 ===')
found = [r for r in rows if ('三文治' in (r['category_name'] or '')
                            or 'LD' in (r['category_name'] or '').upper()
                            or '特软' in (r['category_name'] or ''))]
for r in found:
    print(' ', dict(r), '| path =', path_of(r))
    print('  子节点 =', [(k['id'], k['category_code'], k['category_name'])
                    for k in rows if k['parent_id'] == r['id']])
    print('  直属商品数 =', con.execute(
        'SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== 2. 07 段分类树（level<=3, 含 code 0701..0710） ===')
for r in rows:
    if str(r['category_code']).startswith('07') and r['level'] <= 3:
        print(f"  id={r['id']:>4} code={str(r['category_code']):<8} "
              f"name={str(r['category_name']):<20} parent={r['parent_id']:<4} "
              f"level={r['level']} sort={r['sort_order']}")

print()
print('=== 3. 目标编号 070601..070606 冲突 ===')
for i in range(1, 10):
    c = '0706%02d' % i
    hit = q('SELECT product_id, product_code, product_name, category_id FROM product WHERE product_code=?', (c,))
    print(' ', c, hit if hit else 'OK(空)')
print('  0706% 现有商品数 =', q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0706%'")[0][0])
print('  0706% 样例 =', q("SELECT product_code,product_name,specification,category_id FROM product "
                          "WHERE product_code LIKE '0706%' ORDER BY product_code LIMIT 12"))
print('  0706% 按分类 =', q("SELECT category_id,COUNT(*) FROM product WHERE product_code LIKE '0706%' GROUP BY category_id"))
print('  0705 / 0707 段样例 =', q("SELECT product_code,product_name,category_id FROM product "
                                 "WHERE product_code LIKE '0705%' OR product_code LIKE '0707%' "
                                 "ORDER BY product_code LIMIT 16"))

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
print('=== 5. 历史单据里相关品名与规格写法 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = q("SELECT product_name, specification, COUNT(*) FROM %s "
           "WHERE product_name LIKE '%%LD%%' OR product_name LIKE '%%三文治%%' "
           "GROUP BY product_name, specification ORDER BY product_name, specification" % t)
    print(f'  {t}: distinct {len(rs)} 组, 总行数 {sum(r[2] for r in rs if isinstance(r[2], int))}')
    for r in rs[:120]:
        print('    ', r)

print()
print('=== 6. product_units 相关配置 ===')
print('  ', q("SELECT id, product_name, spec_keyword, yards_per_piece, is_usingyardforcounting, allowed_units "
             "FROM product_units WHERE product_name LIKE '%LD%' OR product_name LIKE '%三文治%' "
             "OR product_name LIKE '%特软%'"))

print()
print('=== 7. 名称含「三文治」的商品分布（按分类） ===')
print('  ', q("SELECT category_id, COUNT(*) FROM product WHERE product_name LIKE '%三文治%' GROUP BY category_id"))
print('  ', q("SELECT product_id,product_code,product_name,specification,category_id FROM product "
             "WHERE product_name LIKE '%LD%' LIMIT 20"))

print()
print('=== 8. 入向外键 / 触发器 / 视图 ===')
print('  product 外键 =', q('PRAGMA foreign_key_list(product)'))
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
print('  views =', q("SELECT name FROM sqlite_master WHERE type='view'"))
print('  voice_phrase_mapping 行数 =', q('SELECT COUNT(*) FROM voice_phrase_mapping')[0])
con.close()
print('\nDONE')
