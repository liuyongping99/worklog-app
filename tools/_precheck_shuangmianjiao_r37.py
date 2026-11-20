# -*- coding: utf-8 -*-
"""双面胶 031137 单条补录：只读预检（不写库）。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _shuangmianjiao_r37_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                                      ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                                      BASELINE_CAT, EXPECTED_CAT)

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=47）===')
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
    'ABORT: cat47 baseline drifted'

print()
print('=== 2. 目标编号 031137 全库占用（必须为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes)
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 1 and all(c.startswith(CATEGORY_CODE) for c in codes)
print('  0311 前缀现有编号 =', [r[0] for r in q(
    "SELECT product_code FROM product WHERE product_code LIKE '0311%' ORDER BY product_code")])
print('  相邻前缀 0310/0312 行数 =',
      q("SELECT substr(product_code,1,4) p, COUNT(*) c FROM product "
        "WHERE product_code LIKE '0310%' OR product_code LIKE '0312%' GROUP BY p ORDER BY p"))

print()
print('=== 3. 第 37 行 031132 已在库且与截图一致（防重复插入）===')
r37 = q("SELECT product_id,product_code,product_name,specification,model,base_unit,"
        "barcode,aux_unit,stock_quantity,aux_quantity,status FROM product WHERE product_code='031132'")
print(' ', r37)
assert len(r37) == 1, 'ABORT: 031132 missing or duplicated'
assert r37[0][1:6] == ('031132', '双面胶', '41mm', '41mm*17y', '卷'), 'ABORT: 031132 content drift'
print('  -> 该行不重复插入')

print()
print('=== 4. 结构自检（本批 1 行）===')
no, code, name, spec, model, base, aux, stock, auxqty = ROWS[0]
assert name == '高粘双面胶' and base == '件' and aux == '1件'
assert spec == '10mmB0' and spec[-1] == '0' and ord(spec[-1]) == 0x30, 'ABORT: spec must end with digit 0'
assert model == '（央士）', 'ABORT: model must be only fullwidth （央士）'
assert [hex(ord(c)) for c in model] == ['0xff08', '0x592e', '0x58eb', '0xff09'], 'ABORT: model bytes'
assert stock is None and auxqty is None, 'ABORT: stock must be double NULL'
assert '\u3000' not in name + spec + model + aux, 'ABORT: full-width space'
print('  spec bytes =', [hex(ord(c)) for c in spec])
print('  model bytes =', [hex(ord(c)) for c in model])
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
                          % t, ('%双面胶%',)))
    print('  %-26s %3d 行，插入前命中 %3d' % (t, len(rs),
          sum(1 for r in rs if match(r['product_name'], r['specification']))))
    for r in rs:
        print('      id=%s name=%r spec=%r bytes=[%s] -> %r'
              % (r['id'], r['product_name'], r['specification'],
                 ' '.join(hex(ord(c)) for c in (r['specification'] or '')),
                 match(r['product_name'], r['specification'])))
print('  注：历史单据 BO 为字母 O(0x4f)，本批规格 B0 为数字 0(0x30)，不补别名。')

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 双面胶 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE ? OR spec_keyword LIKE ? ORDER BY id",
    ('%双面胶%', '%双面胶%')))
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
