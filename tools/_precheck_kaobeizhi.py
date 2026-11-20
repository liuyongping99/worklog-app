# -*- coding: utf-8 -*-
"""拷贝纸 15 行「清空后插入」：只读预检（不写库）。

与增量插入的区别：
1. 目标编号 010701..010715 已存在（属预期，需确认恰好这 15 条、全在节点17）
2. node17 现有 15 条，删除后插入 15 条，总数不变（1668）
3. 历史单据有引用（按文本回填），需记录替换前后命中差异
"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _kaobeizhi_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, ROWS,
                             BASELINE_TOTAL, EXPECTED_TOTAL, BASELINE_CAT, EXPECTED_CAT,
                             EXPECTED_CODES, EXPECTED_CODE_SET, DIFF_VS_EXISTING)

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=17）===')
node = dict(con.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print(' ', node)
print('  子节点 =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=?',
                     (CATEGORY_ID,)))
cats = [dict(r) for r in con.execute('SELECT * FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in cats}
parts, cur = [], node
while cur:
    parts.append('%s(%s)' % (cur['category_name'], cur['id']))
    cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
print('  路径 =', ' / '.join(reversed(parts)))
assert node['category_code'] == CATEGORY_CODE, 'ABORT: category code mismatch'
assert node['category_name'] == CATEGORY_NAME, 'ABORT: category name mismatch'
assert node['parent_id'] == 2 and node['level'] == 3, 'ABORT: parent/level mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'
assert con.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                   (CATEGORY_ID,)).fetchone()[0] == BASELINE_CAT, \
    'ABORT: node count drifted'
print('  兄弟节点(父2) =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=2 ORDER BY sort_order'))

print()
print('=== 2. 目标 15 编号占用（必须恰好全在节点17）===')
codes = [r[1] for r in ROWS]
assert codes == EXPECTED_CODES and sorted(codes) == EXPECTED_CODE_SET
assert len(set(codes)) == 15 and all(c.startswith(CATEGORY_CODE) for c in codes)
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  占用数 =', len(occ))
for o in occ:
    print('   ', o)
assert len(occ) == 15, 'ABORT: expected exactly 15 existing rows, got %d' % len(occ)
assert all(o[2] == CATEGORY_ID for o in occ), 'ABORT: some target code lives outside node17'
assert sorted(o[1] for o in occ) == EXPECTED_CODE_SET, 'ABORT: occupied code set mismatch'
# 节点17 全量必须就是这 15 个编号（不允许有额外行被误删）
cat_codes = sorted(x[0] for x in q('SELECT product_code FROM product WHERE category_id=?', (CATEGORY_ID,)))
assert cat_codes == EXPECTED_CODE_SET, 'ABORT: node17 has extra/missing codes: %r' % cat_codes
print('  节点17 全量编号 =', cat_codes, '(与目标集合完全一致)')

print()
print('=== 3. 库内差异确认（截图 vs 现状，逐字段）===')
by_code = {dict(r)['product_code']: dict(r) for r in con.execute(
    'SELECT * FROM product WHERE category_id=?', (CATEGORY_ID,))}
for code, diffs in sorted(DIFF_VS_EXISTING.items()):
    for field, old, new in diffs:
        now = by_code[code][field]
        assert now == old, 'ABORT: %s.%s now=%r expected old=%r' % (code, field, now, old)
        print('  %s %-16s %r -> %r' % (code, field, old, new))
print('  差异字段全部与现状吻合（共 %d 处）' % sum(len(v) for v in DIFF_VS_EXISTING.values()))

print()
print('=== 4. 结构自检（本批 15 行）===')
for idx, r in enumerate(ROWS):
    no, code, name, spec, model, base, aux, stock, auxqty = r
    assert no == idx + 1 and code == EXPECTED_CODES[idx]
    assert base in ('令', '张') and aux in ('1令', '1张')
    assert (base == '张') == (aux == '1张'), 'ABORT: base/aux unit mismatch row %s' % no
    for s in (name, spec, model, base, aux, auxqty):
        if s is not None:
            assert ' ' not in s and '\u3000' not in s, 'ABORT: space in row %s: %r' % (no, s)
    if stock is not None:
        assert auxqty is not None and auxqty.startswith(str(stock).rstrip('0').rstrip('.')), \
            'ABORT: stock/auxqty arith row %s: %r %r' % (no, stock, auxqty)
    else:
        assert auxqty is None, 'ABORT: stock NULL but auxqty set row %s' % no
print('  规格清单 =', [r[3] for r in ROWS])
print('  型号清单 =', [r[4] for r in ROWS])
print('  库存/辅助数量 =', [(r[7], r[8]) for r in ROWS if r[7] is not None])
print('  STRUCTURE PASS（8 行有数量，7 行 NULL）')

print()
print('=== 5. 计数基线 ===')
tables = ('product', 'product_categories', 'shipping_records', 'inbound_records',
          'loading_order_records', 'product_units', 'voice_phrase_mapping',
          'category_prompts', 'shipping_images', 'placement_marks', 'loading_order_images')
for t in tables:
    print('  %-26s %s' % (t, q('SELECT COUNT(*) FROM "%s"' % t)[0][0]))
print('  全表编号唯一性 =', q('SELECT COUNT(*), COUNT(DISTINCT product_code) FROM product')[0])
print('  max product_id =', q('SELECT MAX(product_id) FROM product')[0][0])
print('  integrity_check =', con.execute('PRAGMA integrity_check').fetchone()[0])
print('  foreign_key_check =', len(list(con.execute('PRAGMA foreign_key_check'))), '行（既存 5 条）')
assert q('SELECT COUNT(*) FROM product')[0][0] == BASELINE_TOTAL
assert BASELINE_CAT == EXPECTED_CAT == 15  # 先删后插，节点内数量不变

print()
print('=== 6. 下游历史单据回填基线（替换前）===')
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')
exact, nm = {}, {}
for p in con.execute('SELECT product_code,product_name,specification FROM product'):
    exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
    nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])


def match(name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = list(con.execute("SELECT id,product_name,specification FROM %s "
                          "WHERE product_name LIKE '%%拷贝纸%%' OR product_name LIKE '%%棉纸%%' "
                          "OR product_name LIKE '%%单拷%%' ORDER BY id" % t))
    hit = sum(1 for r in rs if match(r['product_name'], r['specification']))
    print('  %-26s %3d 行，替换前命中 %3d' % (t, len(rs), hit))

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE ? OR product_name LIKE ?",
    ('%拷贝纸%', '%棉纸%')))
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
print('  product 表 FK 清单 =', q('PRAGMA foreign_key_list("product")'))

print()
print('=== 8. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('  GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('  PROBE ERROR =', repr(e))

con.close()
print('\nPRECHECK PASS (read-only)')
