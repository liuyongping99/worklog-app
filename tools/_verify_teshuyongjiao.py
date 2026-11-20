# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：特殊用途胶 4 行插入后的全库 diff + 下游命中率。

备份路径由 tools/_teshuyongjiao_backup_path.txt 提供（插入脚本写入），保证可复跑。
"""
import os
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _teshuyongjiao_data import (CATEGORY_ID, ROWS, EXPECTED_TOTAL, EXPECTED_CAT,
                                 EXPECTED_CODES)

with open(r'D:\WORKLOG-APP\tools\_teshuyongjiao_backup_path.txt', encoding='ascii') as f:
    BAK_PATH = f.read().strip()
print('BACKUP =', BAK_PATH)

LIVE = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:' + BAK_PATH + '?mode=ro'
live = sqlite3.connect(LIVE, uri=True)
bak = sqlite3.connect(BAK, uri=True)
live.row_factory = sqlite3.Row
bak.row_factory = sqlite3.Row


def table_map(con, table):
    return {r[0]: tuple(r) for r in con.execute('SELECT * FROM %s' % table)}


print('\n=== 1. 双表逐行全字段 diff（备份 vs 现网）===')
new_codes = [r[1] for r in ROWS]
for t in ('product', 'product_categories'):
    aa, bb = table_map(bak, t), table_map(live, t)
    added = sorted(set(bb) - set(aa))
    gone = sorted(set(aa) - set(bb))
    changed = sorted(k for k in (set(aa) & set(bb)) if aa[k] != bb[k])
    print('%s: backup=%d live=%d | ADDED=%d | REMOVED=%d | CHANGED=%d'
          % (t, len(aa), len(bb), len(added), len(gone), len(changed)))
    if t == 'product':
        print('  added ids =', added)
        if gone or changed:
            raise SystemExit('ABORT: unexpected removal/change of existing rows')
        if len(added) != 4 or added != list(range(min(added), min(added) + 4)):
            raise SystemExit('ABORT: new ids not 4 consecutive')
        got_codes = [dict(live.execute('SELECT * FROM product WHERE product_id=?', (i,)).fetchone())
                     ['product_code'] for i in added]
        if sorted(got_codes) != sorted(new_codes):
            raise SystemExit('ABORT: added codes mismatch: %r' % got_codes)
        print('  added codes (by product_id order) =', got_codes)
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print('\n=== 2. 节点 / 编号 / 完整性 ===')
node = dict(live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print('node 52 =', node)
print('0319 前缀行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0319%'").fetchone()[0])
print('category_id=52 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                                           (CATEGORY_ID,)).fetchone()[0], '| expected', EXPECTED_CAT)
print('product 总行数 =', live.execute('SELECT COUNT(*) FROM product').fetchone()[0],
      '| expected =', EXPECTED_TOTAL)
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(
    c.startswith(node['category_code']) for c in
    [r[0] for r in live.execute('SELECT product_code FROM product WHERE category_id=?', (CATEGORY_ID,))]))
print('编号集合 =', [r[0] for r in live.execute(
    'SELECT product_code FROM product WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,))],
    '| 截图行序 =', EXPECTED_CODES)
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))
print('兄弟节点 七B水46/双面胶47/文具胶49/美纹纸50/牛皮胶51/补强带53 行数 =',
      *[live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (i,)).fetchone()[0]
        for i in (46, 47, 49, 50, 51, 53)])
print('相似名节点 牛皮纸(19) 行数 =',
      live.execute('SELECT COUNT(*) FROM product WHERE category_id=19').fetchone()[0],
      '（应保持不变）')

print('\n=== 3. 关联表行数（备份 vs 现网）===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a0 = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b0 = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print('  %-26s backup=%-6s live=%-6s %s'
          % (t, a0, b0, 'OK' if a0 == b0 else 'DIFF (运行时数据)'))

print('\n=== 4. 下游历史单据编号回填（match_code 四级口径复现）===')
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
KW = ("product_name LIKE '%PU胶%' OR product_name LIKE '%处理剂%' "
      "OR product_name LIKE '%醋酸丁酯%' OR product_name LIKE '%多正%' "
      "OR product_name LIKE '%一哥%' OR product_name LIKE '%五金贴%'")
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, KW)))
    b0 = sum(1 for r in rows if match_code(idx_before, r['product_name'], r['specification']))
    a0 = sum(1 for r in rows if match_code(idx_after, r['product_name'], r['specification']))
    print('  %-26s %3d 行 | 插入前命中 %3d | 现在命中 %3d' % (t, len(rows), b0, a0))

print('  --- 全库历史单据按品名分组，检查是否有任何组因本次插入而变差 ---')
lost, improved = [], []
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

print('\n=== 5. 现网特殊用途胶清单（category_id=52，按 product_id）===')
for r in live.execute('SELECT product_id,product_code,product_name,specification,model,'
                      'base_unit,aux_unit,stock_quantity,aux_quantity,category_id FROM product '
                      'WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,)):
    print(' ', tuple(r))
print('=== 5b. product_units 相关配置（应为空，一行未动）===')
print(' ', list(live.execute("SELECT * FROM product_units WHERE product_name LIKE ? "
                             "OR product_name LIKE ? OR spec_keyword LIKE ?",
                             ('%PU胶%', '%处理剂%', '%特殊用途胶%'))))
print('=== 5c. 行1 算术自检 ===')
r1 = dict(live.execute("SELECT stock_quantity,aux_unit,aux_quantity FROM product "
                       "WHERE product_code='031901'").fetchone())
print(' ', r1, '| typeof =', live.execute("SELECT typeof(stock_quantity) FROM product "
                                          "WHERE product_code='031901'").fetchone()[0],
      '| stock*1 =', r1['stock_quantity'] * 1, 'vs auxqty', r1['aux_quantity'])
print('=== 5d. 行4 单位双 NULL 逐字段 ===')
r4 = dict(live.execute("SELECT base_unit,aux_unit,barcode,cost_price,conversion_rate,preset_price "
                       "FROM product WHERE product_code='031903'").fetchone())
print(' ', r4)

print('\n=== 6. 服务探活 / 备份文件 ===')
for url in ('http://127.0.0.1:5050/shipping-records', 'http://127.0.0.1:5050/products'):
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            r.read(200)
            print('GET', url, '->', r.status, '| final url =', r.geturl())
    except Exception as e:
        print('PROBE ERROR', url, '=', repr(e))
print('backup exists =', os.path.exists(BAK_PATH),
      '| size =', os.path.getsize(BAK_PATH) if os.path.exists(BAK_PATH) else None)

live.close()
bak.close()
print('\nVERIFY DONE')
