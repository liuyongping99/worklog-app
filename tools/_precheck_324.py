# -*- coding: utf-8 -*-
"""卷装324：只读预检（节点/冲突/约束/文本快照影响面）。"""
import sqlite3
from collections import Counter

DB = r'D:\WORKLOG-APP\worklog.db'
c = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
c.row_factory = sqlite3.Row
CID = 180
CODES = ['050204%02d' % i for i in range(1, 14)]

print('--- node ---')
print(tuple(c.execute('select id,category_code,category_name,parent_id,level from product_categories where id=?', (CID,)).fetchone()))
print('node product count =', c.execute('select count(*) from product where category_id=?', (CID,)).fetchone()[0])
q = 'select product_code,product_id,category_id,product_name,specification,model from product where product_code in (%s)' % ','.join('?'*13)
print('existing codes:', [tuple(r) for r in c.execute(q, CODES).fetchall()] or 'NONE')
print('--- baselines ---')
for t in ('product','product_categories','product_units','ocr_match_event','shipping_records','loading_orders','inbound_records','task_items','placement_marks'):
    print(t, c.execute('select count(*) from '+t).fetchone()[0])
print('--- FK / integrity ---')
print(c.execute("select sql from sqlite_master where name='product'").fetchone()[0])
print('integrity', c.execute('PRAGMA integrity_check').fetchone()[0])
print('fk_violations', len(list(c.execute('PRAGMA foreign_key_check'))))
print('--- 中密 text snapshots (should be unrelated legacy) ---')
for t in ('shipping_records','inbound_records','ocr_match_event'):
    cols=[r['name'] for r in c.execute('PRAGMA table_info(%s)'%t)]
    txt=[x for x in cols if x in ('product_name','specification','model')]
    if not txt: continue
    where=' or '.join(['%s like ?'%x for x in txt])
    for r in c.execute('select rowid,%s from %s where %s limit 10'%(','.join(txt),t,where),['%中密%']*len(txt)):
        print(t,tuple(r))
print('--- product_units 中密 ---')
ucols=[r['name'] for r in c.execute('PRAGMA table_info(product_units)')]
print('cols',ucols)
for r in c.execute("select * from product_units where product_name like '%中密%' or product_name like '%海绵%' or remark like '%中密%'"):
    print(tuple(r))
