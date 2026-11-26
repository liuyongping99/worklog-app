# -*- coding: utf-8 -*-
"""特规海绵 只读预检：节点唯一性 / 冲突 / 约束 / 文本快照影响面。"""
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
c = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
c.row_factory = sqlite3.Row

print('=== 1. NODE 183 (three-way) ===')
for r in c.execute("SELECT id,category_code,category_name,parent_id,level,status,updated_at "
                   "FROM product_categories WHERE id=183 OR category_code='050202' "
                   "OR category_name='特规海绵'"):
    print(dict(r))
print('parent =', dict(c.execute(
    'SELECT id,category_code,category_name FROM product_categories WHERE id=59').fetchone()))
print('subnodes of 183 =', [tuple(r) for r in c.execute(
    'SELECT id,category_code,category_name FROM product_categories WHERE parent_id=183')])
print('rows in 183 =', c.execute('SELECT COUNT(*) FROM product WHERE category_id=183').fetchone()[0])
print('codes 050205% anywhere =', c.execute(
    "SELECT COUNT(*) FROM product WHERE product_code LIKE '050205%'").fetchone()[0])

print('=== 2. CONFLICTS ===')
for r in c.execute("SELECT product_code,category_id,product_name,specification,model "
                   "FROM product WHERE product_name LIKE '%片装海绵%' OR product_name LIKE '%324%' "
                   "OR product_name LIKE '%329%' OR specification LIKE '%1.5米*2米%' LIMIT 30"):
    print(tuple(r))
print('name-like count =', c.execute(
    "SELECT COUNT(*) FROM product WHERE product_name LIKE '%片装海绵%' OR product_name LIKE '%324%' "
    "OR product_name LIKE '%329%'").fetchone()[0])

print('=== 3. CONSTRAINTS ===')
for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
    for f in c.execute('PRAGMA foreign_key_list(%s)' % t):
        if f['table'] == 'product':
            print('inbound FK: %s -> product.%s on_delete=%s' % (t, f['to'], f['on_delete']))
print('product FKs =', [tuple(r) for r in c.execute('PRAGMA foreign_key_list(product)')])
print('FK violations =', len(list(c.execute('PRAGMA foreign_key_check'))))
print('integrity =', c.execute('PRAGMA integrity_check').fetchone()[0])

print('=== 4. TEXT-SNAPSHOT IMPACT ===')
for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
    cols = [r['name'] for r in c.execute('PRAGMA table_info(%s)' % t)]
    if 'product_name' in cols and 'specification' in cols and t != 'product':
        n = c.execute("SELECT COUNT(*) FROM %s WHERE product_name LIKE '%%片装海绵%%' "
                      "OR product_name LIKE '%%324#%%' OR product_name LIKE '%%329#%%'" % t).fetchone()[0]
        print('  %-34s rows_like=%d' % (t, n))
print('=== 5. product_units (YPP) ===')
for r in c.execute("SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
                   "FROM product_units WHERE product_name LIKE '%海绵%' OR spec_keyword LIKE '%329%' "
                   "OR spec_keyword LIKE '%324%' OR spec_keyword LIKE '%海绵%'"):
    print(tuple(r))
print('=== 6. BASELINE ===')
print('product total =', c.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('categories total =', c.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
c.close()
