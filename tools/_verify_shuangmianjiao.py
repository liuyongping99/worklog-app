# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：双面胶 36 行插入后的全库 diff + 下游命中率。"""
import os
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _shuangmianjiao_data import CATEGORY_ID, ROWS, EXPECTED_TOTAL

LIVE = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261116_144258.db?mode=ro'          # 本次插入前

live = sqlite3.connect(LIVE, uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK, uri=True)
bak.row_factory = sqlite3.Row


def table_map(con, table):
    return {r[0]: tuple(r) for r in con.execute('SELECT * FROM %s' % table)}


print('=== 1. 双表逐行全字段 diff（备份 vs 现网）===')
new_codes = [r[1] for r in ROWS]
for t in ('product', 'product_categories'):
    a, b = table_map(bak, t), table_map(live, t)
    added = sorted(set(b) - set(a))
    gone = sorted(set(a) - set(b))
    changed = sorted(k for k in (set(a) & set(b)) if a[k] != b[k])
    print('%s: backup=%d live=%d | ADDED=%d | REMOVED=%d | CHANGED=%d'
          % (t, len(a), len(b), len(added), len(gone), len(changed)))
    if t == 'product':
        print('  added ids =', added[:3], '..', added[-3:])
        if gone or changed:
            raise SystemExit('ABORT: unexpected removal/change of existing rows')
        if len(added) != 36 or added != list(range(min(added), min(added) + 36)):
            raise SystemExit('ABORT: new ids not 36 consecutive')
        got_codes = [dict(live.execute('SELECT * FROM product WHERE product_id=?', (i,)).fetchone())
                     ['product_code'] for i in added]
        if sorted(got_codes) != sorted(new_codes):
            raise SystemExit('ABORT: added codes mismatch')
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点 / 编号 / 完整性 ===')
node = dict(live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print('node 47 =', node)
print('0311 前缀行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0311%'").fetchone()[0])
print('相邻前缀 0305/0306/0307/0308/0309/0312 行数 =',
      *[live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0305%'").fetchone()[0],
        live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0306%'").fetchone()[0],
        live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0307%'").fetchone()[0],
        live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0308%'").fetchone()[0],
        live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0309%'").fetchone()[0],
        live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0312%'").fetchone()[0]])
print('category_id=47 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                                           (CATEGORY_ID,)).fetchone()[0], '| expected 36')
print('product 总行数 =', live.execute('SELECT COUNT(*) FROM product').fetchone()[0],
      '| expected =', EXPECTED_TOTAL)
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(
    c.startswith(node['category_code']) for c in
    [r[0] for r in live.execute('SELECT product_code FROM product WHERE category_id=?', (CATEGORY_ID,))]))
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))
print('兄弟节点 白胶42 / 电油43 / 伟明44 / 衣车油45 / 七B水46 / 双面胶47 行数 =',
      *[live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (i,)).fetchone()[0]
        for i in (42, 43, 44, 45, 46, 47)])

print()
print('=== 3. 关联表行数（备份 vs 现网）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print('  %-26s backup=%-6s live=%-6s %s'
          % (t, a, b, 'OK' if a == b else 'DIFF (运行时数据)'))

print()
print('=== 4. 下游历史单据编号回填（match_code 四级口径复现）===')
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')


def build(con):
    exact, nm = {}, {}
    for p in con.execute('SELECT product_code, product_name, specification FROM product'):
        exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
        nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])
    return exact, nm


def match_code(idx, name, spec):
    exact, nm = idx
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


idx_before, idx_after = build(bak), build(live)
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute('SELECT product_name, specification FROM %s WHERE product_name LIKE ?'
                            % t, ('%双面胶%',)))
    b0 = sum(1 for r in rows if match_code(idx_before, r['product_name'], r['specification']))
    a0 = sum(1 for r in rows if match_code(idx_after, r['product_name'], r['specification']))
    print('  %-26s %3d 行 | 插入前命中 %3d | 现在命中 %3d'
          % (t, len(rows), b0, a0))

print('  --- 未命中的历史行明细（⚠️ 规格 BO=字母O vs 主数据 B0=数字0）---')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    for r in live.execute('SELECT id,product_name,specification FROM %s WHERE product_name LIKE ?'
                          % t, ('%双面胶%',)):
        got = match_code(idx_after, r['product_name'], r['specification'])
        print('      %-24s id=%-5s name=%r spec=%r bytes=[%s] -> %r'
              % (t, r['id'], r['product_name'], r['specification'],
                 ' '.join(hex(ord(c)) for c in (r['specification'] or '')), got))

print('  --- 全库历史单据按品名分组，检查是否有任何组因本次插入而变差 ---')
lost = []
improved = []
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    groups = {}
    for r in live.execute('SELECT product_name,specification FROM %s' % t):
        k = (r['product_name'], r['specification'])
        groups[k] = groups.get(k, 0) + 1
    for k, n in groups.items():
        b0 = match_code(idx_before, *k)
        a0 = match_code(idx_after, *k)
        if a0 != b0:
            (improved if a0 else lost).append((t, k[0], k[1], n, b0, a0))
print('  命中变化的组：改善 %d 组，变差 %d 组' % (len(improved), len(lost)))
print('  改善组 =', improved[:10])
print('  变差组 =', lost[:10])
if lost:
    raise SystemExit('ABORT: downstream code backfill regressed')

print()
print('=== 5. 现网双面胶 清单（category_id=47，按 id；仅列首 3 + 特殊行 + 末 4）===')
allrows = list(live.execute('SELECT product_id,product_code,product_name,specification,model,'
                           'base_unit,aux_unit,stock_quantity,aux_quantity FROM product '
                           'WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,)))
for r in allrows[:3] + [allrows[3], allrows[14]] + allrows[-4:]:
    print(' ', tuple(r))
print('=== 5b. product_units 双面胶 配置（应为空，一行未动）===')
print(' ', list(live.execute("SELECT * FROM product_units WHERE product_name LIKE ? "
                             "OR spec_keyword LIKE ?", ('%双面胶%', '%双面胶%'))))

print()
print('=== 6. 服务探活 / 备份文件 ===')
for url in ('http://127.0.0.1:5050/shipping-records', 'http://127.0.0.1:5050/products'):
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            r.read(200)
            print('GET', url, '->', r.status, '| final url =', r.geturl())
    except Exception as e:
        print('PROBE ERROR', url, '=', repr(e))
p = r'D:\BAK\worklog_20261116_144258.db'
print('backup exists =', os.path.exists(p), '| size =', os.path.getsize(p) if os.path.exists(p) else None)

live.close(); bak.close()
print('\nVERIFY DONE')
