# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：封箱胶 23 条商品插入后的全库 diff + 下游命中率。"""
import sqlite3
import urllib.request

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261114_192415.db?mode=ro'
CATEGORY_ID = 48
EXPECTED_CODES = ['0312%02d' % i for i in range(1, 24)]

live = sqlite3.connect(DB, uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect(BAK, uri=True)
bak.row_factory = sqlite3.Row


def table_map(con, table):
    return {r[0]: tuple(r) for r in con.execute('SELECT * FROM %s' % table)}


print('=== 1. 双表逐行全字段 diff（两边统一 tuple）===')
for t in ('product', 'product_categories'):
    a, b = table_map(bak, t), table_map(live, t)
    added = sorted(set(b) - set(a))
    gone = sorted(set(a) - set(b))
    changed = sorted(k for k in (set(a) & set(b)) if a[k] != b[k])
    print(f'{t}: backup={len(a)} live={len(b)} | ADDED={len(added)} {added[:3]}..{added[-3:]} '
          f'| REMOVED={gone} | CHANGED={changed}')
    if t == 'product':
        if gone or changed or len(added) != 23:
            raise SystemExit('ABORT: product diff unexpected')
        if added != list(range(min(added), min(added) + 23)):
            raise SystemExit('ABORT: new product ids not consecutive')
        print('  new product_id range =', min(added), '..', max(added))
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点与商品三路交叉验证 ===')
node = live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node 48 =', dict(node))
print('parent 4 =', dict(live.execute(
    'SELECT id, category_code, category_name FROM product_categories WHERE id=4').fetchone()))
print('0312% 行数 =', live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0312%'").fetchone()[0])
print('category_id=48 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
print('名称含封箱胶 行数 =', live.execute(
    "SELECT COUNT(*) FROM product WHERE product_name LIKE '%封箱胶%'").fetchone()[0])
codes = [r[0] for r in live.execute('SELECT product_code FROM product WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,))]
print('编号清单 == 031201..031223 =', codes == EXPECTED_CODES)
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(c.startswith(node['category_code']) for c in codes))
print('型号 NULL 行 =', [(r[0], r[1]) for r in live.execute(
    'SELECT product_code, product_name FROM product WHERE category_id=? AND model IS NULL', (CATEGORY_ID,))])
print('换算辅助单位行 =', [tuple(r) for r in live.execute(
    "SELECT product_code, aux_unit, stock_quantity, aux_quantity FROM product "
    "WHERE category_id=? AND aux_unit LIKE '%=%' ORDER BY product_code", (CATEGORY_ID,))])
print('基本单位分布 =', [tuple(r) for r in live.execute(
    'SELECT base_unit, COUNT(*) FROM product WHERE category_id=? GROUP BY base_unit', (CATEGORY_ID,))])
print('印刷封箱胶行 =', [tuple(r) for r in live.execute(
    "SELECT product_code, specification FROM product WHERE category_id=? "
    "AND product_name='印刷封箱胶' ORDER BY product_code", (CATEGORY_ID,))])

print()
print('=== 3. 关联 / 完整性 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF"}')
print('LIVE integrity_check =', live.execute('PRAGMA integrity_check').fetchone()[0])
print('LIVE foreign_key_check =', len(list(live.execute('PRAGMA foreign_key_check'))),
      '| BACKUP =', len(list(bak.execute('PRAGMA foreign_key_check'))))
print('product_units 封箱胶 =', [tuple(r) for r in live.execute(
    "SELECT id, product_name, yards_per_piece, is_usingyardforcounting FROM product_units "
    "WHERE product_name LIKE '%封箱胶%'")])

print()
print('=== 4. 下游历史单据编号回填（match_code 四级口径复现）===')
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')


def build_index(con):
    exact, nm = {}, {}
    for p in con.execute('SELECT product_code, product_name, specification FROM product'):
        exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
        nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])
    return exact, nm


WHERE = "product_name LIKE '%封箱胶%'"
for label, con in (('插入前(备份)', bak), ('插入后(生产)', live)):
    exact, nm = build_index(con)

    def mc(name, spec):
        return (exact.get((name, spec)) or exact.get((name, ''))
                or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')

    total = hit_n = 0
    print(' ', label)
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rows = list(con.execute('SELECT id, product_name, specification FROM %s WHERE %s' % (t, WHERE)))
        hits = [mc(r['product_name'], r['specification']) for r in rows]
        total += len(rows)
        hit_n += sum(1 for h in hits if h)
        print(f'    {t}: {len(rows)} 行，命中 {sum(1 for h in hits if h)} 行',
              '|', [(r['specification'], h) for r, h in zip(rows, hits)][:6])
    print(f'    合计 {total} 行，命中 {hit_n} 行，未命中 {total - hit_n} 行')

print()
print('=== 4b. 按品名+规格拆分命中（插入后）===')
exact, nm = build_index(live)
for t in ('inbound_records', 'loading_order_records', 'shipping_records'):
    for r in live.execute('SELECT id, product_name, specification FROM %s WHERE %s' % (t, WHERE)):
        name, spec = r['product_name'], r['specification']
        code = (exact.get((name, spec)) or exact.get((name, ''))
                or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')
        print(f'  {t:<24} id={r["id"]:<6} {name} | {spec} -> {code or "未匹配"}')

print()
print('=== 5. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('PROBE ERROR =', repr(e))

live.close()
bak.close()
