# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：腊光纸 8 行插入后的全库 diff + 下游编号回填命中率。"""
import sqlite3
import urllib.request

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261114_1630.db?mode=ro'
EXPECTED_NEW_CODES = {'010801', '010802', '010803', '010804',
                      '010805', '010806', '010807', '010808'}

live = sqlite3.connect(DB, uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK, uri=True)
bak.row_factory = sqlite3.Row

# 两边统一转成 tuple 再比，避免 Row vs tuple 造成「全表 changed」的假阳性。
live_rows = {r[0]: tuple(r) for r in live.execute('SELECT * FROM product')}
bak_rows = {r[0]: tuple(r) for r in bak.execute('SELECT * FROM product')}
added = set(live_rows) - set(bak_rows)
gone = set(bak_rows) - set(live_rows)
changed = {k for k in (set(live_rows) & set(bak_rows)) if live_rows[k] != bak_rows[k]}
print('=== 1. 备份(插入前) vs 生产 逐行全字段 diff ===')
print('BACKUP rows =', len(bak_rows), '| LIVE rows =', len(live_rows))
print('ADDED IDS =', sorted(added), '| REMOVED =', sorted(gone), '| CHANGED =', sorted(changed))
print('ADDED count == 8 =', len(added) == 8, '| no removal / no change =', not gone and not changed)
print('ADDED codes == expected =', {live_rows[i][1] for i in added} == EXPECTED_NEW_CODES)

print()
print('=== 2. 三路交叉验证 ===')
print("编号 0108% 行数 =", live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0108%'").fetchone()[0])
print('category_id=18 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=18').fetchone()[0])
print('名称含「光纸」行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_name LIKE '%光纸%'").fetchone()[0])
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', len(live_rows))
print('节点 18 =', tuple(live.execute('SELECT id, category_code, category_name, parent_id FROM product_categories WHERE id=18').fetchone()))
print('父节点 2 =', tuple(live.execute('SELECT id, category_name FROM product_categories WHERE id=2').fetchone()))

print()
print('=== 3. 其它表行数（备份 vs 生产）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'product_categories', 'category_prompts'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF"}')

print()
print('=== 4. 完整性 ===')
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check count =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))

print()
print('=== 5. 下游编号回填命中率（复现 Product.match_code 四级口径）===')
prods = list(live.execute('SELECT product_code, product_name, specification FROM product'))
exact, nm = {}, {}
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')
for p in prods:
    exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
    nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])


def match_code(name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute(
        "SELECT id, product_name, specification FROM %s WHERE product_name LIKE '%%光纸%%'" % t))
    hit = [(r['id'], r['product_name'], r['specification'], match_code(r['product_name'], r['specification']))
           for r in rows]
    print(f'{t}: {len(rows)} 行，命中 {sum(1 for h in hit if h[3])} 行')
    for h in hit:
        print('   id=%-5s %-8s %-20s -> %s' % (h[0], h[1], h[2] or '(空)', h[3] or '未匹配'))

print()
print('=== 6. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('PROBE ERROR =', repr(e))

live.close()
bak.close()
