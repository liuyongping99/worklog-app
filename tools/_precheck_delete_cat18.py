# -*- coding: utf-8 -*-
"""只读预检：删除「纸类(2) / 腊光纸(18)」下 8 条商品前的影响面盘点。

SOP B-1 / B-2：节点唯一性 + DB 层强制约束 + 业务层软关联。
本脚本只读，不产生任何写入。
"""
import sqlite3

DB = 'worklog.db'
CATEGORY_ID = 18
EXPECTED_ROWS = [
    (268, '010801', '腾光纸', '54*64*200', '令'),
    (269, '010802', '腾光纸', '100*70*200', '令'),
    (270, '010803', '腾光纸', '100*70*250', '令'),
    (271, '010804', '腾光纸', '90*60*200', '令'),
    (272, '010805', '腾光纸', '100*70*280', '令'),
    (273, '010806', '腾光纸', '104*74*380', '令'),
    (1233, '010807', '印刷蜡光纸', '定制70*70cm', '张'),
    (281, '010808', '印刷蜡光纸', '定制78*110cm', '张'),
]
EXPECTED_IDS = [r[0] for r in EXPECTED_ROWS]

con = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row

print('=== 1. 目标分类节点唯一性 / 父链 / 子节点 ===')
node = con.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node =', dict(node) if node else None)
print('parent =', dict(con.execute('SELECT * FROM product_categories WHERE id=?', (node['parent_id'],)).fetchone()))
print('同名节点 =', [dict(r) for r in con.execute(
    'SELECT id, category_name, parent_id FROM product_categories WHERE category_name=?', (node['category_name'],))])
print('子节点 =', [dict(r) for r in con.execute(
    'SELECT id, category_name FROM product_categories WHERE parent_id=?', (CATEGORY_ID,))])
print('同编码前缀 0108 的节点 =', [dict(r) for r in con.execute(
    "SELECT id, category_code, category_name FROM product_categories WHERE category_code LIKE '0108%'")])

print()
print('=== 2. 待删 8 行逐字段复核 ===')
rows = [dict(r) for r in con.execute(
    'SELECT product_id, product_code, product_name, category_id, specification, base_unit, '
    'status, weight_category_id FROM product WHERE category_id=? ORDER BY product_id',
    (CATEGORY_ID,))]
for r in rows:
    print(' ', r)
actual = [(r['product_id'], r['product_code'], r['product_name'], r['specification'], r['base_unit']) for r in rows]
print('LIST MATCHES LAST QUERY =', sorted(actual) == sorted(EXPECTED_ROWS), '| count =', len(rows))
print('weight_category_id 非 NULL 行数 =',
      con.execute('SELECT COUNT(*) FROM product WHERE category_id=? AND weight_category_id IS NOT NULL',
                  (CATEGORY_ID,)).fetchone()[0])

print()
print('=== 3. DB 层强制约束：入向 / 出向外键 ===')
print('product 出向 FK =', [tuple(r) for r in con.execute('PRAGMA foreign_key_list(product)')])
tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
inbound = []
for t in tables:
    for fk in con.execute('PRAGMA foreign_key_list("%s")' % t):
        if (fk[2] or '').lower() == 'product':
            inbound.append((t, fk[3], fk[4], fk[5], fk[6]))
print('指向 product 的入向 FK =', inbound)
print('触发器 =', [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")])
print('视图 =', [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='view'")])

print()
print('=== 4. 入向引用实数据 ===')
ph = ','.join('?' * len(EXPECTED_IDS))
print('voice_phrase_mapping 引用这 8 个 id =',
      con.execute('SELECT COUNT(*) FROM voice_phrase_mapping WHERE product_id IN (%s)' % ph,
                  EXPECTED_IDS).fetchone()[0])
print('voice_phrase_mapping 全表行数 =', con.execute('SELECT COUNT(*) FROM voice_phrase_mapping').fetchone()[0])

print()
print('=== 5. 业务层软关联（历史单据只存文本快照）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    n = con.execute("SELECT COUNT(*) FROM %s WHERE product_name LIKE '%%光纸%%' OR specification LIKE '%%光纸%%'" % t).fetchone()[0]
    print(f'{t}: 名称/规格含「光纸」= {n} 行')
    for r in con.execute("SELECT id, product_name, specification, quantity, unit FROM %s "
                         "WHERE product_name LIKE '%%光纸%%' LIMIT 8" % t):
        print('   ', tuple(r))
print('product_units 名称含「光纸」 =', [tuple(r) for r in con.execute(
    "SELECT id, product_name, spec_keyword FROM product_units WHERE product_name LIKE '%光纸%'")])
print('category_prompts 列 =', [r[1] for r in con.execute('PRAGMA table_info(category_prompts)')])
print('category_prompts 行数 =', con.execute('SELECT COUNT(*) FROM category_prompts').fetchone()[0])

print()
print('=== 6. 当前计数基线 ===')
print('product 总数 =', con.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('category_id=18 行数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
print('纸类(2) 直属行数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=2').fetchone()[0])
print('integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])
print('foreign_key_check =', con.execute('PRAGMA foreign_key_check').fetchall()[:8])
con.close()
