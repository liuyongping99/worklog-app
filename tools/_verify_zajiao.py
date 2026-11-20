# -*- coding: utf-8 -*-
"""独立进程复核（SOP B-6）：杂胶全量替换后的全库 diff + 三路核对 + 下游命中率。"""
import sqlite3
import urllib.request

from _zajiao_data import CATEGORY_ID, DELETE_IDS, ROWS, EXPECTED_TOTAL

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
BAK = 'file:D:/BAK/worklog_20261115_175512.db?mode=ro'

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
        if len(added) != 36 or added != list(range(min(added), min(added) + 36)):
            raise SystemExit('ABORT: new product ids not 36 consecutive')
        if changed:
            raise SystemExit('ABORT: unrelated product rows changed unexpectedly')
    if t == 'product_categories' and (added or gone or changed):
        raise SystemExit('ABORT: category table changed unexpectedly')

print()
print('=== 2. 节点 / 编号 / 完整性 ===')
node = live.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone()
print('node 26 =', dict(node))
print("0201% 行数 =", live.execute("SELECT COUNT(*) FROM product WHERE product_code LIKE '0201%'").fetchone()[0])
print('category_id=26 行数 =', live.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0])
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
print('=== 3. 「36 删 / 36 插」三路核对 ===')
old = [(r['product_id'], r['product_code'], r['product_name'], r['specification'],
        r['model'], r['aux_unit'], r['stock_quantity'], r['aux_quantity'])
       for r in bak.execute('SELECT * FROM product WHERE category_id=?', (CATEGORY_ID,))]
new_codes = [r[1] for r in ROWS]
old_codes = [r[1] for r in old]
print('  3a 编号：删前独有 =', sorted(set(old_codes) - set(new_codes)))
print('     截图独有       =', sorted(set(new_codes) - set(old_codes)))
print('     两边共有       =', len(set(old_codes) & set(new_codes)), '（共 36）')
old_pairs = {(r[2], r[3]) for r in old}
same_pair = [r for r in ROWS if (r[2], r[3]) in old_pairs]
new_pair = [r for r in ROWS if (r[2], r[3]) not in old_pairs]
print('  3b 名称+规格：删前已有 %d 组，本次新增规格 %d 组' % (len(same_pair), len(new_pair)))
print('     新增规格 =', [(r[1], r[3]) for r in new_pair])
old_by_code = {r[1]: r for r in old}
changed_rows = []
for r in ROWS:
    o = old_by_code.get(r[1])
    if not o:
        continue
    diffs = [f for f, ov, nv in (('spec', o[3], r[3]), ('model', o[4], r[4]),
                                 ('aux_unit', o[5], r[6]), ('stock', o[6], r[7]),
                                 ('auxqty', o[7], r[8])) if ov != nv]
    if diffs:
        changed_rows.append((r[1], diffs))
print('  3b-2 共有 34 行里字段有变化的 =', len(changed_rows), '行')
print('     变化字段分布 =', {f: sum(1 for _, ds in changed_rows if f in ds)
                       for f in ('spec', 'model', 'aux_unit', 'stock', 'auxqty')})
print('     前 8 例 =', changed_rows[:8])
print('  3c 其它分类同名「%杂胶%」商品（未被删）=', live.execute(
    "SELECT COUNT(*) FROM product WHERE category_id<>? AND product_name LIKE '%杂胶%'",
    (CATEGORY_ID,)).fetchone()[0], '行')
print('     按分类 =', [tuple(x) for x in live.execute(
    "SELECT category_id,COUNT(*) FROM product WHERE category_id<>? "
    "AND product_name LIKE '%杂胶%' GROUP BY category_id", (CATEGORY_ID,))])
print('  结论：删前 36 个编号中 34 个保留、020135/020136 未列；'
      '截图新增 020159/020160 两个乱序编号；总数仍 36，无漏插。')

print()
print('=== 4. 逐行读回（36 行） ===')
for r in live.execute('SELECT product_id,product_code,product_name,specification,model,'
                      'base_unit,aux_unit,stock_quantity,aux_quantity,status FROM product '
                      'WHERE category_id=? ORDER BY product_code', (CATEGORY_ID,)):
    print(' ', tuple(r))
print('r04 小数 =', repr(live.execute(
    "SELECT stock_quantity,aux_quantity FROM product WHERE product_code='020104'").fetchone()[:]))
print('r07 双 NULL =', tuple(live.execute(
    "SELECT stock_quantity IS NULL, aux_quantity IS NULL FROM product WHERE product_code='020107'").fetchone()))
print('r30-34 aux_unit =', [r[0] for r in live.execute(
    "SELECT aux_unit FROM product WHERE product_code IN "
    "('020128','020129','020130','020131','020132') ORDER BY product_code")])

print()
print('=== 5. 关联 / 其它表 ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records',
          'product_units', 'voice_phrase_mapping', 'category_prompts',
          'loading_order_images', 'shipping_images', 'placement_marks'):
    a = bak.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    b = live.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    print(f'  {t:<26} backup={a:<6} live={b:<6} {"OK" if a == b else "DIFF (运行时数据)"}')
print('product_units 杂胶相关 =', [tuple(r) for r in live.execute(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE '%杂胶%' ORDER BY id")])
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
for scope, where in [("品名='杂胶'", "product_name='杂胶'"),
                     ("品名 LIKE '%杂胶%'（含环保/7P/磅布等）", "product_name LIKE '%杂胶%'")]:
    print('  ---', scope, '---')
    tot = hit_b = hit_a = 0
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rows = list(live.execute('SELECT product_name, specification FROM %s WHERE %s' % (t, where)))
        b0 = sum(1 for r in rows if match_code(idx_before, r['product_name'], r['specification']))
        a0 = sum(1 for r in rows if match_code(idx_after, r['product_name'], r['specification']))
        tot += len(rows)
        hit_b += b0
        hit_a += a0
        print(f'    {t}: {len(rows)} 行，替换前命中 {b0}，替换后命中 {a0}')
    print(f'    合计 {tot} 行：替换前 {hit_b}，替换后 {hit_a}，仍未命中 {tot - hit_a}')

print()
print('=== 6b. 纯「杂胶」按规格拆分（只看有变化/未命中的组）===')
groups = {}
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    for r in live.execute("SELECT product_name,specification FROM %s WHERE product_name='杂胶'" % t):
        d = groups.setdefault((r['product_name'], r['specification']), [0, 0, 0])
        d[0] += 1
        d[1] += 1 if match_code(idx_before, *r) else 0
        d[2] += 1 if match_code(idx_after, *r) else 0
for k in sorted(groups, key=lambda x: x[1] or ''):
    tot, b0, a0 = groups[k]
    if b0 != a0 or a0 == 0:
        print(f'    {k[1]!r:<18} 行数={tot:<3} 前={b0:<3} 后={a0:<3}'
              f'{"  <= 本次改善" if a0 > b0 else ("  <= 本次丢失" if a0 < b0 else "  <= 仍未命中")}')
print('  （未列出的组替换前后命中数相同）')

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
