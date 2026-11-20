# -*- coding: utf-8 -*-
"""A级大度灰板 18 行「清空后插入」：只读预检（不写库）。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _adjiahui_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, ROWS,
                            BASELINE_TOTAL, EXPECTED_TOTAL, BASELINE_CAT, EXPECTED_CAT,
                            EXPECTED_OLD_IDS, EXPECTED_CODE_SET, DIFF_VS_EXISTING)

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row

def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]

print('=== 1. 节点信息（严格 category_id=101）===')
node = dict(con.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print(' ', node)
print('  子节点 =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)))
cats = [dict(r) for r in con.execute('SELECT * FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in cats}
parts, cur = [], node
while cur:
    parts.append('%s(%s)' % (cur['category_name'], cur['id']))
    cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
print('  路径 =', ' / '.join(reversed(parts)))
assert node['category_code'] == CATEGORY_CODE, 'ABORT: category code mismatch'
assert node['category_name'] == CATEGORY_NAME, 'ABORT: category name mismatch'
assert node['parent_id'] == 11 and node['level'] == 4, 'ABORT: parent/level mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'
assert con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0] == BASELINE_CAT, \
    'ABORT: node count drifted'
print('  兄弟节点(父11) =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=11 ORDER BY sort_order'))

print()
print('=== 2. 删前节点全量 = 显式 id 清单（防误删）===')
old = q('SELECT product_id,product_code,product_name FROM product WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,))
print('  现有一共 %d 条:' % len(old))
for o in old:
    print('   ', o)
assert sorted(o[0] for o in old) == sorted(EXPECTED_OLD_IDS), 'ABORT: old id set mismatch'
old_codes = sorted(o[1] for o in old)
exp_old_codes = sorted('010104%02d' % i for i in range(1, 19))
assert old_codes == exp_old_codes, 'ABORT: old code set mismatch'

print()
print('=== 3. 目标 18 编号（02..19，无 01，新增 19）===')
codes = [r[1] for r in ROWS]
assert len(codes) == 18 and len(set(codes)) == 18 and sorted(codes) == EXPECTED_CODE_SET
assert '01010401' not in codes and '01010419' in codes
assert all(c.startswith(CATEGORY_CODE) for c in codes)
occ = q('SELECT product_id,product_code,category_id FROM product WHERE product_code IN (%s) ORDER BY product_code'
        % ','.join('?' * len(codes)), codes)
print('  目标编号已占用 = %d 条（均为预期；01010419 尚不存在）' % len(occ))
assert len(occ) == 17, 'ABORT: expected 17 occupied (19 is new), got %d' % len(occ)
assert all(o[2] == CATEGORY_ID for o in occ)
assert not q('SELECT product_id FROM product WHERE product_code=?', ('01010419',)), 'ABORT: 01010419 already exists'
print('  01010401 将被移除、01010419 新增；编号集合位移，总数不变')

print()
print('=== 4. 库内差异确认（截图 vs 现状，逐字段）===')
by_code = {dict(r)['product_code']: dict(r) for r in con.execute('SELECT * FROM product WHERE category_id=?', (CATEGORY_ID,))}
for code, diffs in sorted(DIFF_VS_EXISTING.items()):
    for field, oldv, new in diffs:
        if field in ('REMOVED', 'ADDED'):
            print('  %s %-16s %s' % (code, field, new))
            continue
        now = by_code[code][field]
        assert now == oldv, 'ABORT: %s.%s now=%r expected old=%r' % (code, field, now, oldv)
        print('  %s %-16s %r -> %r' % (code, field, oldv, new))
print('  差异字段全部与现状吻合')

print()
print('=== 5. 结构自检（本批 18 行）===')
for idx, r in enumerate(ROWS):
    no, code, name, spec, model, base, aux, stock, auxqty = r
    assert no == idx + 1
    assert base == '张' and aux == '1张', 'ABORT: unit row %s' % no
    # 本批品名「绿精灵 特规」含一个半角空格，其余字段不含空格
    assert name.count(' ') in (0, 1), 'ABORT: name row %s %r' % (no, name)
    for s in (spec, model, auxqty):
        if s is not None:
            assert ' ' not in s and '\u3000' not in s, 'ABORT: space in row %s: %r' % (no, s)
    if stock is not None:
        assert auxqty is not None and auxqty.startswith(str(stock)), \
            'ABORT: stock/auxqty arith row %s: %r %r' % (no, stock, auxqty)
    else:
        assert auxqty is None, 'ABORT: stock NULL but auxqty set row %s' % no
print('  规格清单 =', [r[3] for r in ROWS])
print('  型号清单 =', [r[4] for r in ROWS])
print('  库存/辅助数量 =', [(r[7], r[8]) for r in ROWS if r[7] is not None])
print('  STRUCTURE PASS（8 行有数量，10 行 NULL）')

print()
print('=== 6. 计数基线 ===')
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
assert BASELINE_CAT == EXPECTED_CAT == BASELINE_TOTAL - 1650  # 18 == 18

print()
print('=== 7. 下游历史单据回填基线（替换前）===')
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
                          "WHERE product_name LIKE '%%A级大度%%' OR product_name LIKE '%%绿精灵%%' "
                          "OR product_name LIKE '%%A级正度%%' ORDER BY id" % t))
    hit = sum(1 for r in rs if match(r['product_name'], r['specification']))
    print('  %-26s %3d 行，替换前命中 %3d' % (t, len(rs), hit))

print()
print('=== 8. product_units / 触发器 / 悬空外键 ===')
print('  product_units 相关 =', q(
    "SELECT id,product_name,spec_keyword FROM product_units WHERE product_name LIKE ? OR product_name LIKE ?",
    ('%大度%', '%绿精灵%')))
print('  triggers =', q("SELECT name FROM sqlite_master WHERE type='trigger'"))
print('  product 表 FK 清单 =', q('PRAGMA foreign_key_list("product")'))

print()
print('=== 9. 服务探活 ===')
try:
    with urllib.request.urlopen('http://127.0.0.1:5050/shipping-records', timeout=8) as r:
        r.read(200)
        print('  GET /shipping-records ->', r.status, '| final url =', r.geturl())
except Exception as e:
    print('  PROBE ERROR =', repr(e))

con.close()
print('\nPRECHECK PASS (read-only)')
