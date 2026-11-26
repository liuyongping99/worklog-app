# -*- coding: utf-8 -*-
"""卷装海绵329(加密) 只读预检：节点唯一性 / 冲突 / 影响面 / 约束。"""
import sqlite3

DB = r'D:/WORKLOG-APP/worklog.db'
c = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
c.row_factory = sqlite3.Row

print('=== 1. NODE (three-way) ===')
for r in c.execute("SELECT id,category_code,category_name,parent_id,level,status "
                   "FROM product_categories WHERE id=179 OR category_code='050201' "
                   "OR category_name LIKE '%卷装海绵329%'"):
    print(dict(r))
print('parent chain:')
p = c.execute('SELECT id,category_code,category_name,parent_id,level FROM product_categories WHERE id=59').fetchone()
print(dict(p))
print('subnodes of 179 =', [tuple(r) for r in c.execute(
    'SELECT id,category_code,category_name FROM product_categories WHERE parent_id=179')])
print('products in 179 =', c.execute('SELECT COUNT(*) FROM product WHERE category_id=179').fetchone()[0])
print('codes 050201% anywhere =', c.execute(
    "SELECT COUNT(*) FROM product WHERE product_code LIKE '050201%'").fetchone()[0])

print('=== 2. CONFLICTS (same name+spec elsewhere) ===')
for r in c.execute("SELECT product_code,category_id,product_name,specification,model "
                   "FROM product WHERE product_name='海绵' OR specification LIKE '%加密%' "
                   "ORDER BY product_code LIMIT 40"):
    print(tuple(r))
print('total name=海绵 or spec like 加密 =', c.execute(
    "SELECT COUNT(*) FROM product WHERE product_name='海绵' OR specification LIKE '%加密%'").fetchone()[0])

print('=== 3. INBOUND FKs / triggers ===')
for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
    fks = c.execute('PRAGMA foreign_key_list(%s)' % t).fetchall()
    for f in fks:
        if f['table'] == 'product':
            print('table %s -> product.%s (on_delete=%s)' % (t, f['to'], f['on_delete']))
print('product own FKs =', [tuple(r) for r in c.execute('PRAGMA foreign_key_list(product)')])
print('FK check violations =', len(list(c.execute('PRAGMA foreign_key_check'))))
print('integrity =', c.execute('PRAGMA integrity_check').fetchone()[0])

print('=== 4. TEXT-SNAPSHOT TABLES ===')
for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
    cols = [r['name'] for r in c.execute('PRAGMA table_info(%s)' % t)]
    if 'product_name' in cols and 'specification' in cols and t != 'product':
        n = c.execute("SELECT COUNT(*) FROM %s WHERE product_name='海绵'" % t).fetchone()[0]
        print('  %-38s cols=%s rows_with_海绵=%d' % (t, cols[:8], n))

print('=== 5. product_units / voice mapping ===')
for t in ('product_units', 'voice_phrase_mapping', 'ocr_match_event'):
    try:
        print(t, 'rows=', c.execute('SELECT COUNT(*) FROM %s' % t).fetchone()[0])
        cols = [r['name'] for r in c.execute('PRAGMA table_info(%s)' % t)]
        print('   cols=', cols)
    except sqlite3.Error as e:
        print(t, 'ERR', e)
print('=== 6. BASELINE ===')
print('product total =', c.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('categories total =', c.execute('SELECT COUNT(*) FROM product_categories').fetchone()[0])
c.close()
