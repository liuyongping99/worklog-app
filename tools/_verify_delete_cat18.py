# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：新连接、新查询方式，逐行比对备份与生产。"""
import sqlite3
import urllib.request

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261114_1618.db?mode=ro'
EXPECTED_DELETED_IDS = {268, 269, 270, 271, 272, 273, 281, 1233}

live = sqlite3.connect(DB, uri=True)
bak = sqlite3.connect(BAK, uri=True)

live_rows = {r[0]: r for r in live.execute('SELECT * FROM product')}
bak_rows = {r[0]: r for r in bak.execute('SELECT * FROM product')}
gone = set(bak_rows) - set(live_rows)
added = set(live_rows) - set(bak_rows)
changed = {k for k in (set(live_rows) & set(bak_rows)) if live_rows[k] != bak_rows[k]}
print('BACKUP product rows =', len(bak_rows), '| LIVE product rows =', len(live_rows))
print('MISSING IDS =', sorted(gone))
print('MISSING == EXPECTED 8 =', gone == EXPECTED_DELETED_IDS)
print('UNEXPECTED NEW IDS =', sorted(added))
print('CHANGED REMAINING ROWS =', sorted(changed))
print()
print('--- 被删行（来自备份，逐字段存档）---')
for k in sorted(gone):
    print(' ', bak_rows[k])
print()

print('=== 三路交叉验证：新库里确无残留 ===')
print("1) 编号前缀 0108% =", live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0108%'").fetchone()[0])
print("2) 名称含 光纸 =", live.execute("SELECT COUNT(*) FROM product WHERE product_name LIKE '%光纸%'").fetchone()[0])
print("3) 分类树 商品/纸类/腊光纸 下 =", live.execute(
    "SELECT COUNT(*) FROM product WHERE category_id IN "
    "(SELECT id FROM product_categories WHERE category_name='腊光纸')").fetchone()[0])
print('节点 18 仍在 =', live.execute('SELECT category_name, parent_id, level FROM product_categories WHERE id=18').fetchone())
print('纸类(2) 子节点数 =', live.execute('SELECT COUNT(*) FROM product_categories WHERE parent_id=2').fetchone()[0])
print()

print('=== 其它表行数（备份 vs 生产，应完全一致或只增不减）===')
tables = ['shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'product_categories', 'category_prompts']
for t in tables:
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF"}')

print()
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check count =', len(list(live.execute('PRAGMA foreign_key_check'))))
print('BACKUP foreign_key_check count =', len(list(bak.execute('PRAGMA foreign_key_check'))))
live.close()
bak.close()

print()
print('=== 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        body = r.read(400)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl(), '| bytes =', len(body))
except Exception as e:
    print('PROBE ERROR =', repr(e))
