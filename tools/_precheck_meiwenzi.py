# -*- coding: utf-8 -*-
"""美纹纸 11 行增量插入：只读预检（不写库）。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _meiwenzi_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                            ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                            BASELINE_CAT, EXPECTED_CAT)

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=50）===')
node = dict(con.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print(' ', node)
print('  子节点 =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=?',
                     (CATEGORY_ID,)))
print('  直属商品数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                                  (CATEGORY_ID,)).fetchone()[0])
cats = [dict(r) for r in con.execute('SELECT * FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in cats}
parts, cur = [], node
while cur:
    parts.append('%s(%s)' % (cur['category_name'], cur['id']))
    cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
print('  路径 =', ' / '.join(reversed(parts)))
assert node['category_code'] == CATEGORY_CODE, 'ABORT: category code mismatch'
assert node['category_name'] == CATEGORY_NAME, 'ABORT: category name mismatch'
assert node['parent_id'] == 4 and node['level'] == 3, 'ABORT: parent/level mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'
assert con.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                   (CATEGORY_ID,)).fetchone()[0] == BASELINE_CAT, \
    'ABORT: node not empty / baseline drifted'

print()
print('=== 2. 11 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes)
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 11 and codes == ['0314%02d' % i for i in range(1, 12)], 'ABORT: code list'
assert all(c.startswith(CATEGORY_CODE) for c in codes), 'ABORT: prefix mismatch'
print('  0314 前缀现有编号 =', q("SELECT product_code FROM product WHERE product_code LIKE '0314%' ORDER BY product_code"))
assert q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0314%'")[0][0] == 0, \
    'ABORT: 0314 prefix unexpectedly occupied'
print('  相邻前缀 0313/0315 行数 =',
      q("SELECT substr(product_code,1,4) p, COUNT(*) c FROM product "
        "WHERE product_code LIKE '0313%' OR product_code LIKE '0315%' GROUP BY p ORDER BY p"))

print()
print('=== 3. 库内「美纹纸」同名商品 ===')
print('  品名含 美纹纸 =', q("SELECT product_code,category_id,product_name,specification "
                        "FROM product WHERE product_name LIKE ?", ('%美纹纸%',)))

print()
print('=== 4. 结构自检（本批 11 行）===')
expected_specs = ['6mm', '8mm', '10mm', '15mm', '12mm', '24mm', '18mm',
                  '20mm', '22mm', '40mm', '50mm']
expected_models = ['6mm*13y', '8mm*13y*336r', '10mm*7y*264r',
                   '13.5mm*10y*168r', '12mm*10y*168r', '22.5mm*19y*108r',
                   None, None, None, '40mm', '50mm']
for idx, (no, code, name, spec, model, base, aux, stock, auxqty) in enumerate(ROWS):
    assert no == idx + 1 and code == '0314%02d' % no, 'ABORT: row_no/code row %s' % no
    assert name == '美纹纸' and base == '件', 'ABORT: name/base_unit row %s' % no
    assert spec == expected_specs[idx], 'ABORT: spec row %s' % no
    assert model == expected_models[idx], 'ABORT: model row %s' % no
    assert aux == '1件', 'ABORT: aux_unit row %s' % no
    assert '\u3000' not in name + spec + (model or '') + aux, 'ABORT: full-width space row %s' % no
    if model is not None:
        assert ' ' not in model, 'ABORT: space inside model row %s' % no
    # 内在算术关系：有数量时 stock == 辅助数量首位数字，且单位为「件」
    if stock is not None:
        assert auxqty == '%d件' % stock, 'ABORT: arithmetic stock/auxqty row %s' % no
    else:
        assert auxqty is None, 'ABORT: auxqty without stock row %s' % no
assert [r[7] for r in ROWS] == [None, 2, None, 1, None, None, None, None, None, None, None], \
    'ABORT: stock pattern (only rows 2 and 4)'
assert ROWS[2][4] == '10mm*7y*264r', 'ABORT: row3 model must be 7y (12 chars)'
assert ROWS[4][4] == '12mm*10y*168r', 'ABORT: row5 model must be 12mm (no .0)'
assert ROWS[5][4] == '22.5mm*19y*108r', 'ABORT: row6 model must be 108r'
assert ROWS[3][4] == '13.5mm*10y*168r', 'ABORT: row4 model must be 168r'
print('  规格清单 =', [r[3] for r in ROWS])
print('  型号清单 =', [r[4] for r in ROWS])
print('  库存/辅助数量 =', [(r[7], r[8]) for r in ROWS])
print('  行4 spec bytes  =', [hex(ord(c)) for c in ROWS[3][3]])
print('  行4 model bytes =', [hex(ord(c)) for c in ROWS[3][4]])
print('  行6 model bytes =', [hex(ord(c)) for c in ROWS[5][4]])
print('  行3 model bytes =', [hex(ord(c)) for c in ROWS[2][4]])
print('  ⚠️ 待确认：规格 15mm↔型号 13.5mm、24mm↔22.5mm 首数字不一致，按图原样保留')
print('  STRUCTURE PASS')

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
assert q('SELECT COUNT(*) FROM product')[0][0] == BASELINE_TOTAL, 'ABORT: baseline total drift'
assert BASELINE_TOTAL + len(ROWS) == EXPECTED_TOTAL
assert BASELINE_CAT + len(ROWS) == EXPECTED_CAT

print()
print('=== 6. 下游历史单据回填基线（插入前）===')
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')
exact, nm = {}, {}
for p in con.execute('SELECT product_code,product_name,specification FROM product'):
    exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
    nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])


def match(name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    rs = list(con.execute('SELECT id,product_name,specification FROM %s WHERE product_name LIKE ?'
                          % t, ('%美纹纸%',)))
    print('  %-26s %3d 行，插入前命中 %3d' % (t, len(rs),
          sum(1 for r in rs if match(r['product_name'], r['specification']))))
    for r in rs[:10]:
        print('      id=%s name=%r spec=%r -> %r'
              % (r['id'], r['product_name'], r['specification'],
                 match(r['product_name'], r['specification'])))

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 美纹纸 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE ? OR spec_keyword LIKE ? ORDER BY id",
    ('%美纹纸%', '%美纹纸%')))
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
