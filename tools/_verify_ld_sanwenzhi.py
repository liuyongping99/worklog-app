# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：LD特软三文治 6 条商品插入后的全库 diff + 下游命中率。"""
import sqlite3
import urllib.request

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261115_155739.db?mode=ro'
CATEGORY_ID = 87
EXPECTED_CODES = ['0706%02d' % i for i in range(1, 7)]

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
    print(f'{t}: backup={len(a)} live={len(b)} | ADDED={len(added)} {added} '
          f'| REMOVED={gone} | CHANGED={changed}')
    if t == 'product':
        if gone or changed or len(added) != 6:
            raise SystemExit('ABORT: product diff unexpected')
        if added != list(range(min(added), min(added) + 6)):
            raise SystemExit('ABORT: new product ids not consecutive')
        print('  new product_id range =', min(added), '..', max(added))
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点与商品三路交叉验证 ===')
node = live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node 87 =', dict(node))
print('parent 8 =', dict(live.execute(
    'SELECT id, category_code, category_name FROM product_categories WHERE id=8').fetchone()))
print("0706% 行数 =", live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0706%'").fetchone()[0])
print('category_id=87 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
print("product_name='LD-特软三文治' 行数 =", live.execute(
    "SELECT COUNT(*) FROM product WHERE product_name='LD-特软三文治'").fetchone()[0])
codes = [r[0] for r in live.execute(
    'SELECT product_code FROM product WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,))]
print('编号清单 == 070601..070606 =', codes == EXPECTED_CODES, codes)
print('全表编号唯一 =', live.execute('SELECT COUNT(DISTINCT product_code) FROM product').fetchone()[0],
      '/', live.execute('SELECT COUNT(*) FROM product').fetchone()[0])
print('商品前缀 == 分类 code =', all(c.startswith(node['category_code']) for c in codes))
print('规格分隔符字节全为 ASCII 0x2d =', all(
    ('-' in (r[0] or '') and '\u2212' not in r[0] and '－' not in r[0])
    for r in live.execute('SELECT specification FROM product WHERE category_id=?', (CATEGORY_ID,))))
print('编号乱序按图原样（070606 -> 0.6） =', [tuple(r) for r in live.execute(
    "SELECT product_code, specification, stock_quantity, aux_quantity FROM product "
    "WHERE category_id=? ORDER BY product_code", (CATEGORY_ID,))])
print('行1 / 行6 双 NULL =', [tuple(r) for r in live.execute(
    "SELECT product_code, stock_quantity, aux_quantity FROM product "
    "WHERE product_code IN ('070601','070605') ORDER BY product_code")])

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
print('product_units LD-特软三文治 =', [tuple(r) for r in live.execute(
    "SELECT id, product_name, yards_per_piece, is_usingyardforcounting FROM product_units "
    "WHERE product_name='LD-特软三文治'")])

print()
print('=== 4. 下游历史单据编号回填（match_code 四级口径复现）===')
prods = list(live.execute('SELECT product_code, product_name, specification FROM product'))
exact, nm = {}, {}
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')
for p in prods:
    exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
    nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])


def match_code(name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


for scope, where in [("品名='LD-特软三文治'", "product_name='LD-特软三文治'"),
                     ("品名 LIKE '%LD%'", "product_name LIKE '%LD%'")]:
    total = hit_n = 0
    print('  ---', scope, '---')
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rows = list(live.execute(
            'SELECT id, product_name, specification FROM %s WHERE %s' % (t, where)))
        hits = [match_code(r['product_name'], r['specification']) for r in rows]
        total += len(rows)
        hit_n += sum(1 for h in hits if h)
        miss = [(r['id'], r['product_name'], r['specification']) for r, h in zip(rows, hits) if not h]
        print(f'    {t}: {len(rows)} 行，命中 {sum(1 for h in hits if h)} 行，未命中 {len(miss)} 行')
        if miss:
            print('      未命中样例 =', miss[:8])
    print(f'    合计 {total} 行，命中 {hit_n} 行，未命中 {total - hit_n} 行')

print()
print('=== 4b. 按品名拆分 + 插入前(备份库)命中率对比 ===')


def hit_by_name(con, where):
    e2, n2 = {}, {}
    for p in con.execute('SELECT product_code, product_name, specification FROM product'):
        e2.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
        n2.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])

    def mc(name, spec):
        return (e2.get((name, spec)) or e2.get((name, ''))
                or n2.get((norm(name), spec)) or n2.get((norm(name), '')) or '')

    out = {}
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        for r in con.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, where)):
            d = out.setdefault(r['product_name'], [0, 0])
            d[0] += 1
            if mc(r['product_name'], r['specification']):
                d[1] += 1
    return out


WHERE = "product_name LIKE '%LD%' OR product_name LIKE '%三文治%'"
before, after = hit_by_name(bak, WHERE), hit_by_name(live, WHERE)
for name2 in sorted(set(before) | set(after)):
    b2, a2 = before.get(name2, [0, 0]), after.get(name2, [0, 0])
    tag = '  <= 本次新增' if a2[1] > b2[1] else ('  <= 有变化(需检查)' if a2[1] != b2[1] else '')
    print(f'  {name2:<24} 插入前 {b2[1]:>3}/{b2[0]:<3}  插入后 {a2[1]:>3}/{a2[0]:<3}{tag}')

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
