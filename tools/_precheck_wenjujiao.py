# -*- coding: utf-8 -*-
"""文具胶 2 行增量插入：只读预检（不写库）。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _wenjujiao_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                             ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                             BASELINE_CAT, EXPECTED_CAT)

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=49）===')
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
assert con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0] == BASELINE_CAT, \
    'ABORT: node not empty / baseline drifted'

print()
print('=== 2. 2 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes)
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 2 and codes == ['031301', '031302'], 'ABORT: code list'
assert all(c.startswith(CATEGORY_CODE) for c in codes), 'ABORT: prefix mismatch'
print('  0313 前缀现有编号 =', q("SELECT product_code FROM product WHERE product_code LIKE '0313%' ORDER BY product_code"))
assert q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0313%'")[0][0] == 0, \
    'ABORT: 0313 prefix unexpectedly occupied'
print('  相邻前缀 0312/0314 行数 =',
      q("SELECT substr(product_code,1,4) p, COUNT(*) c FROM product "
        "WHERE product_code LIKE '0312%' OR product_code LIKE '0314%' GROUP BY p ORDER BY p"))

print()
print('=== 3. 库内「文具胶」同名商品 ===')
print('  品名含 文具胶 =', q("SELECT product_code,category_id,product_name,specification "
                        "FROM product WHERE product_name LIKE ?", ('%文具胶%',)))

print()
print('=== 4. 结构自检（本批 2 行）===')
for no, code, name, spec, model, base, aux, stock, auxqty in ROWS:
    assert name == '文具胶', 'ABORT: name row %s' % no
    assert base == '条', 'ABORT: base_unit row %s' % no
    assert spec and model and aux, 'ABORT: empty spec/model/aux row %s' % no
    assert stock is None and auxqty is None, 'ABORT: stock must be double NULL row %s' % no
    assert '\u3000' not in name + spec + model + aux, 'ABORT: full-width space row %s' % no
    assert aux.endswith('0卷') and aux[-2] == '0' and ord(aux[-2]) == 0x30, \
        'ABORT: aux last digit must be ASCII 0 row %s' % no
    assert '=' in aux and aux.count('=') == 2, 'ABORT: aux must have two equals row %s' % no
assert [r[0] for r in ROWS] == [1, 2], 'ABORT: row_no sequence'
assert ROWS[0][3] == '12*480r' and ROWS[0][4] == '11*480r*38y', 'ABORT: row1 spec/model (12 vs 11 by design)'
assert ROWS[1][3] == '18*320r*大码' and ROWS[1][4] == '18*320r*35m', 'ABORT: row2 spec/model'
assert ROWS[0][6] == '1件=48条=480卷' and ROWS[1][6] == '1件=40条=320卷', 'ABORT: aux units'
print('  行1 spec bytes =', [hex(ord(c)) for c in ROWS[0][3]])
print('  行1 model bytes =', [hex(ord(c)) for c in ROWS[0][4]])
print('  行2 spec bytes =', [hex(ord(c)) for c in ROWS[1][3]])
print('  行2 model bytes =', [hex(ord(c)) for c in ROWS[1][4]])
print('  行1 aux bytes =', [hex(ord(c)) for c in ROWS[0][6]])
print('  行2 aux bytes =', [hex(ord(c)) for c in ROWS[1][6]])
print('  ⚠️ 待确认：行1 规格首数字 12 与型号首数字 11 不一致，按图原样保留')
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
                          % t, ('%文具胶%',)))
    print('  %-26s %3d 行，插入前命中 %3d' % (t, len(rs),
          sum(1 for r in rs if match(r['product_name'], r['specification']))))
    for r in rs[:10]:
        print('      id=%s name=%r spec=%r -> %r'
              % (r['id'], r['product_name'], r['specification'],
                 match(r['product_name'], r['specification'])))

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 文具胶 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE ? OR spec_keyword LIKE ? ORDER BY id",
    ('%文具胶%', '%文具胶%')))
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
