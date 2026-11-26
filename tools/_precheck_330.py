# -*- coding: utf-8 -*-
"""卷装海绵330：只读预检（节点/冲突/约束/文本快照影响面）。"""
import sqlite3
from collections import Counter

DB = r'D:\WORKLOG-APP\worklog.db'
c = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
c.row_factory = sqlite3.Row

CODES = ['05020303', '05020301', '05020302', '05020304', '05020305', '05020306',
         '05020311', '05020307', '05020308', '05020309', '05020310']
CID = 181

print('--- node ---')
print(tuple(c.execute('select id,category_code,category_name,parent_id,level from product_categories where id=?', (CID,)).fetchone()))
print('node product count =', c.execute('select count(*) from product where category_id=?', (CID,)).fetchone()[0])
print('code set complete =', sorted(CODES) == ['050203%02d' % i for i in range(1, 12)])
print('duplicate codes in list =', [k for k, v in Counter(CODES).items() if v > 1])

print('--- conflicts in DB ---')
q = 'select product_code,product_id,category_id,product_name,specification,model from product where product_code in (%s)' % ','.join('?' * len(CODES))
rows = c.execute(q, CODES).fetchall()
print('existing codes:', [tuple(r) for r in rows] or 'NONE')

print('--- baseline totals ---')
for t in ['product', 'product_categories', 'product_units', 'ocr_match_event',
          'shipping_records', 'loading_orders', 'inbound_records', 'task_items']:
    try:
        print(t, c.execute('select count(*) from %s' % t).fetchone()[0])
    except Exception as e:
        print(t, 'ERR', e)

print('--- FK definition ---')
print(c.execute("select sql from sqlite_master where name='product'").fetchone()[0])
print('foreign_keys violations (ro):', c.execute('PRAGMA foreign_key_check').fetchall()[:10])

print('--- text snapshot impact: 海绵/高弹/050203 ---')
for t in ['shipping_records', 'loading_orders', 'inbound_records', 'task_items', 'ocr_match_event']:
    try:
        cols = [r['name'] for r in c.execute('PRAGMA table_info(%s)' % t)]
        txt = [x for x in cols if x in ('product_name', 'specification', 'model', 'product_code')]
        if not txt:
            continue
        where = ' or '.join(['%s like ?' % x for x in txt]) + ' or product_code like ?' if 'product_code' in txt else ' or '.join(['%s like ?' % x for x in txt])
        args = ['%高弹%'] * len(txt) + (['%050203%'] if 'product_code' in txt else [])
        n = c.execute('select count(*) from %s where %s' % (t, where), args).fetchone()[0]
        print(t, '高弹/050203 hits =', n)
    except Exception as e:
        print(t, 'ERR', e)

print('--- product_units for 海绵/高弹 ---')
ucols = [r['name'] for r in c.execute('PRAGMA table_info(product_units)')]
print('product_units columns:', ucols)
utxt = [x for x in ucols if x in ('product_name', 'specification', 'remark', 'note', 'rule_text')]
if utxt:
    uwhere = ' or '.join(['%s like ?' % x for x in utxt])
    for r in c.execute('select * from product_units where ' + uwhere, ['%高弹%'] * len(utxt)):
        print(tuple(r))
print('product_units total', c.execute('select count(*) from product_units').fetchone()[0])

print('--- 高弹历史快照明细（前后应不变） ---')
for t in ('shipping_records', 'inbound_records', 'ocr_match_event'):
    cols = [r['name'] for r in c.execute('PRAGMA table_info(%s)' % t)]
    txt = [x for x in cols if x in ('product_name', 'specification', 'model')]
    if not txt:
        continue
    where = ' or '.join(['%s like ?' % x for x in txt])
    for r in c.execute('select %s from %s where %s limit 20' % (','.join(['rowid'] + txt), t, where), ['%高弹%'] * len(txt)):
        print(t, tuple(r))

print('--- audit scripts/worklog state ---')
print('integrity:', c.execute('PRAGMA integrity_check').fetchone()[0])
