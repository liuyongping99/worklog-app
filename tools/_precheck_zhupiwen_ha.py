# -*- coding: utf-8 -*-
"""猪皮纹HA 节点 / 0701xx 编号 只读预检（不写库）"""
import sqlite3

DB = 'worklog.db'
con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    try:
        return [tuple(r) for r in con.execute(sql, args)]
    except Exception as e:
        return [('ERR', str(e))]


print('=== 0. 表结构 ===')
print('product_categories 列 =', [r[1] for r in con.execute('PRAGMA table_info(product_categories)')])
print('product 列 =', [r[1] for r in con.execute('PRAGMA table_info(product)')])

print('\n=== 1. 名称含 猪皮纹 / HA 的分类节点 ===')
for r in con.execute("SELECT * FROM product_categories WHERE category_name LIKE '%猪皮纹%' OR category_name LIKE '%HA%' ORDER BY id"):
    print(' ', dict(r))

print('\n=== 2. code 以 0701 开头的分类节点 ===')
for r in con.execute("SELECT * FROM product_categories WHERE category_code LIKE '0701%' ORDER BY category_code"):
    print(' ', dict(r))

print('\n=== 3. 猪皮纹HA 候选节点的父节点 / 子节点 / 同级 ===')
cands = [dict(r) for r in con.execute("SELECT * FROM product_categories WHERE category_name LIKE '%猪皮纹%'")]
for c in cands:
    cid = c['id']
    print(' 节点', cid, c.get('category_name'), 'parent=', c.get('parent_id'), 'code=', c.get('category_code'))
    print('   父:', [dict(r) for r in con.execute('SELECT * FROM product_categories WHERE id=?', (c.get('parent_id'),))])
    print('   子:', [dict(r) for r in con.execute('SELECT id,category_name,category_code,level,sort_order,status FROM product_categories WHERE parent_id=? ORDER BY sort_order,id', (cid,))])
    print('   同级:', [tuple(r) for r in con.execute(
        'SELECT id,category_name,category_code,level,sort_order FROM product_categories WHERE parent_id=? ORDER BY sort_order,id',
        (c.get('parent_id'),))])

print('\n=== 4. 目标编号 070101..070136 冲突检查 ===')
codes = [f'0701{i:02d}' for i in range(1, 37)]
for x in codes:
    hit = q('SELECT product_id,product_code,product_name,specification,category_id,status FROM product WHERE product_code=?', (x,))
    if hit:
        print('  冲突', x, hit)
print('  0701% 现有商品数 =', q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0701%'")[0][0])
print('  0701% 样例 =', q("SELECT product_code,product_name,specification,category_id FROM product WHERE product_code LIKE '0701%' ORDER BY product_code LIMIT 12"))

print('\n=== 5. 计数基线 ===')
for t in ['product', 'product_categories', 'shipping_records', 'inbound_records',
          'loading_order_records', 'product_units', 'voice_phrase_mapping',
          'category_prompts', 'shipping_record_images', 'inbound_record_images',
          'loading_order_images']:
    print(f'  {t}:', q(f'SELECT COUNT(*) FROM {t}')[0])
print('  全表编号唯一性 =', q('SELECT COUNT(*), COUNT(DISTINCT product_code) FROM product')[0])
print('  integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])
print('  foreign_key_check =', q('PRAGMA foreign_key_check'))

print('\n=== 6. 历史单据里「猪皮纹」品名与规格写法 ===')
for t in ['shipping_records', 'inbound_records', 'loading_order_records']:
    cols = [r[1] for r in con.execute(f'PRAGMA table_info({t})')]
    name_col = 'product_name' if 'product_name' in cols else None
    spec_col = 'specification' if 'specification' in cols else None
    if not name_col:
        print(f'  {t}: 无 product_name 列, 列={cols}')
        continue
    if spec_col:
        rs = q(f"SELECT {name_col},{spec_col},COUNT(*) FROM {t} WHERE {name_col} LIKE '%猪皮纹%' GROUP BY {name_col},{spec_col} ORDER BY {name_col},{spec_col}")
    else:
        rs = q(f"SELECT {name_col},COUNT(*) FROM {t} WHERE {name_col} LIKE '%猪皮纹%' GROUP BY {name_col}")
    print(f'  {t}: distinct {len(rs)} 组')
    for r in rs[:80]:
        print('    ', r)

print('\n=== 7. product_units 相关配置 ===')
print('  列 =', [r[1] for r in con.execute('PRAGMA table_info(product_units)')])
print('  ', q("SELECT * FROM product_units WHERE product_name LIKE '%猪皮纹%' OR product_name LIKE '%HA%'"))

print('\n=== 8. 触发器 / 视图 / 入向外键 ===')
print('  triggers =', q("SELECT name,tbl_name FROM sqlite_master WHERE type='trigger'"))
print('  views =', q("SELECT name FROM sqlite_master WHERE type='view'"))
print('  voice_phrase_mapping 引用目标编号? =', q("SELECT COUNT(*) FROM voice_phrase_mapping")[0])
print('  product 外键定义 =', [r for r in q('PRAGMA foreign_key_list(product)')])

con.close()
print('\nDONE')
