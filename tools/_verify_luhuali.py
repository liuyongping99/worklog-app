# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：露华里全量替换后的全库 diff + 三路核对 + 下游命中率。"""
import sqlite3
import urllib.request

from _luhuali_data import CATEGORY_ID, DELETE_IDS, ROWS, EXPECTED_TOTAL

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261115_173526.db?mode=ro'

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
    print(f'{t}: backup={len(a)} live={len(b)} | ADDED={len(added)} | REMOVED={len(gone)} '
          f'| CHANGED={len(changed)}')
    if t == 'product':
        print('  removed ids =', gone)
        print('  added ids   =', added)
        if gone != sorted(DELETE_IDS):
            raise SystemExit('ABORT: removed ids != explicit delete list')
        if len(added) != 16 or added != list(range(min(added), min(added) + 16)):
            raise SystemExit('ABORT: new product ids not 16 consecutive')
        if changed:
            raise SystemExit('ABORT: existing product rows changed unexpectedly')
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点 / 编号 / 完整性 ===')
node = live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node 28 =', dict(node))
print("0203% 行数 =", live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0203%'").fetchone()[0])
print('category_id=28 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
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

print()
print('=== 3. 「23 删 / 16 插」条数差三路核对 ===')
old = [(r['product_id'], r['product_code'], r['product_name'], r['specification'])
       for r in bak.execute('SELECT * FROM product WHERE category_id=?', (CATEGORY_ID,))]
new_codes = [r[1] for r in ROWS]
old_codes = [r[1] for r in old]
print('  3a 编号：删除但截图没有 =', sorted(set(old_codes) - set(new_codes)))
print('     截图有但删前没有   =', sorted(set(new_codes) - set(old_codes)))
print('     两边都有           =', len(set(old_codes) & set(new_codes)))
print('  3b 名称+规格：截图组合在删前已存在 =')
old_pairs = {(r[2], r[3]) for r in old}
for r in ROWS:
    pair = (r[2], r[3])
    print(f'     {r[1]} {pair[0]!r} {pair[1]!r} -> {"删前已有" if pair in old_pairs else "删前无（本次新增规格）"}')
print('  3c 删前 23 条在其它分类的同名+规格 =', [tuple(x) for x in live.execute(
    "SELECT product_code,product_name,specification,category_id FROM product "
    "WHERE category_id<>? AND product_name LIKE '%露华里%'", (CATEGORY_ID,))])
print('  结论：删前 23 条中 8 条编号截图未列，截图又带来 1 个新编号 020324，'
      '净差 23 - 8 + 1 = 16（不是漏插 7 条）；按名称+规格核对，'
      '删前已有的 8 组完全一致、另 8 组是截图新增规格；其它分类无同名商品。')

print()
print('=== 4. 逐行读回 + 字节核对 ===')
for r in live.execute('SELECT product_id,product_code,product_name,specification,model,'
                      'base_unit,aux_unit,stock_quantity,aux_quantity,status FROM product '
                      'WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,)):
    print(' ', tuple(r))
print('r02 model 字节 =', [hex(ord(c)) for c in live.execute(
    "SELECT model FROM product WHERE product_code='020301'").fetchone()[0]])
print('r10 spec 字节 =', [hex(ord(c)) for c in live.execute(
    "SELECT specification FROM product WHERE product_code='020316'").fetchone()[0]])
print('r16 双 NULL =', tuple(live.execute(
    "SELECT stock_quantity IS NULL, aux_quantity IS NULL FROM product WHERE product_code='020322'").fetchone()))

print()
print('=== 5. 关联 / 其它表 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF (运行时数据)"}')
print('product_units 露华里 =', [tuple(r) for r in live.execute(
    "SELECT id, product_name, yards_per_piece, is_usingyardforcounting FROM product_units "
    "WHERE product_name LIKE '%露华里%'")])
print('voice_phrase_mapping 引用旧 id =', live.execute(
    'SELECT COUNT(*) FROM voice_phrase_mapping WHERE product_id IN (%s)'
    % ','.join('?' * len(DELETE_IDS)), DELETE_IDS).fetchone()[0])

print()
print('=== 6. 下游历史单据编号回填（match_code 四级口径复现）===')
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
WHERE = "product_name LIKE '%露华里%'"
print('--- 按 品名+规格 拆分：替换前 vs 替换后 ---')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, WHERE)))
    groups = {}
    for r in rows:
        k = (r['product_name'], r['specification'])
        d = groups.setdefault(k, [0, 0, 0])
        d[0] += 1
        d[1] += 1 if match_code(idx_before, *k) else 0
        d[2] += 1 if match_code(idx_after, *k) else 0
    print(' ', t, '总行数', len(rows))
    for k in sorted(groups, key=lambda x: (x[0], x[1] or '')):
        tot, b0, a0 = groups[k]
        tag = '  <= 本次改善' if a0 > b0 else ('  <= 本次丢失' if a0 < b0 else ('  <= 仍未命中' if a0 == 0 else ''))
        print(f'    {k[0]!r:<18} {k[1]!r:<16} 行数={tot:<3} 前={b0:<3} 后={a0:<3}{tag}')

tot = hit_b = hit_a = 0
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, WHERE)))
    tot += len(rows)
    hit_b += sum(1 for r in rows if match_code(idx_before, r['product_name'], r['specification']))
    hit_a += sum(1 for r in rows if match_code(idx_after, r['product_name'], r['specification']))
print(f'合计 {tot} 行：替换前命中 {hit_b}，替换后命中 {hit_a}，仍未命中 {tot - hit_a}')

print()
print('=== 7. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('PROBE ERROR =', repr(e))

live.close()
bak.close()
print('\nDONE')
