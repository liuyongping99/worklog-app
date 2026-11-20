# -*- coding: utf-8 -*-
"""弹力胶1.4 节点 / 020601xx 编号 只读预检（不写库）
本次用户意图是「更新」而非「插入」，故重点是把库里现有该节点商品全字段拉出来，
以便和截图逐行比对差异。
"""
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


print('=== 1. 名称含「弹力胶」的分类节点 ===')
found = [r for r in rows if '弹力胶' in (r['category_name'] or '')]
for r in found:
    print(f"  id={r['id']:>4} code={str(r['category_code']):<8} name={str(r['category_name']):<18} "
          f"parent={r['parent_id']:<4} level={r['level']} sort={r['sort_order']} status={r['status']} | {path_of(r)}")
    print('    子节点 =', [(k['id'], k['category_code'], k['category_name']) for k in rows if k['parent_id'] == r['id']])
    print('    直属商品数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (r['id'],)).fetchone()[0])

print()
print('=== 2. 02 段 / 0206 段分类树 ===')
for r in rows:
    if str(r['category_code']).startswith('0206') or (str(r['category_code']).startswith('02') and r['level'] <= 3):
        print(f"  id={r['id']:>4} code={str(r['category_code']):<8} name={str(r['category_name']):<18} "
              f"parent={r['parent_id']:<4} level={r['level']} sort={r['sort_order']} | {path_of(r)}")

print()
print('=== 3. 0206% 商品清单（本次可能要更新的对象） ===')
print('  product 列 =', [x[1] for x in con.execute('PRAGMA table_info(product)')])
rs = list(con.execute("SELECT * FROM product WHERE product_code LIKE '0206%' ORDER BY product_code"))
print('  0206% 总数 =', len(rs))
for r in rs:
    d = dict(r)
    print('  ', d['product_id'], d['product_code'], repr(d['product_name']),
          repr(d['specification']), 'model=', repr(d['model']),
          'base=', repr(d['base_unit']), 'aux=', repr(d['aux_unit']),
          'stock=', d['stock_quantity'], 'auxq=', repr(d['aux_quantity']),
          'cat=', d['category_id'], 'status=', d['status'], 'created=', d['created_at'])

print()
print('  0206% 按分类 =', q("SELECT category_id,COUNT(*) FROM product WHERE product_code LIKE '0206%' GROUP BY category_id"))
print('  product_name 含「弹力胶」总数 =',
      con.execute("SELECT COUNT(*) FROM product WHERE product_name LIKE '%弹力胶%'").fetchone()[0])
print('  product_name 含「弹力胶」样例 =',
      q("SELECT product_id,product_code,product_name,specification,category_id FROM product "
        "WHERE product_name LIKE '%弹力胶%' ORDER BY product_code LIMIT 20"))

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
print('=== 5. 历史单据里「弹力胶」品名与规格写法（用于判断更新后回填影响） ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs2 = q("SELECT product_name, specification, COUNT(*) FROM %s "
            "WHERE product_name LIKE '%%弹力胶%%' "
            "GROUP BY product_name, specification ORDER BY product_name, specification" % t)
    print(f'  {t}: distinct {len(rs2)} 组, 总行数 {sum(r[2] for r in rs2 if isinstance(r[2], int))}')
    for r in rs2[:60]:
        print('    ', r)

print()
print('=== 6. product_units 相关配置 ===')
print('  ', q("SELECT id, product_name, spec_keyword, yards_per_piece, is_usingyardforcounting, allowed_units "
             "FROM product_units WHERE product_name LIKE '%弹力胶%'"))

print()
print('=== 7. 入向外键 / 触发器 / 视图 ===')
print('  product 外键 =', q('PRAGMA foreign_key_list(product)'))
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
print('  views =', q("SELECT name FROM sqlite_master WHERE type='view'"))
print('  voice_phrase_mapping 行数 =', q('SELECT COUNT(*) FROM voice_phrase_mapping')[0])
con.close()
print('\nDONE')
