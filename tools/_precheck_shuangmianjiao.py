# -*- coding: utf-8 -*-
"""双面胶 36 行增量插入：只读预检（不写库）"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _shuangmianjiao_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                                  ROWS, BASELINE_TOTAL, EXPECTED_TOTAL)

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
con = sqlite3.connect(DB, uri=True)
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
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS), 'ABORT: code prefix mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'
assert con.execute('SELECT COUNT(*) FROM product WHERE category_id=?', (CATEGORY_ID,)).fetchone()[0] == 0, \
    'ABORT: node not empty'

print()
print('=== 2. 36 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes[0], '..', codes[-1], '| 共', len(codes))
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 36, 'ABORT: duplicate code in list'
assert codes == ['0311%02d' % i for i in range(1, 37)], 'ABORT: code sequence must be 031101..031136'
print('  0311 前缀全库占用 =', q("SELECT product_code,category_id,product_name FROM product "
                              "WHERE product_code LIKE '0311%' ORDER BY product_code"))
assert q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0311%'")[0][0] == 0, \
    'ABORT: 0311 prefix unexpectedly occupied'
print('  相邻前缀 0305/0306/0307/0308/0309/0312 行数 =',
      q("SELECT substr(product_code,1,4) p, COUNT(*) c FROM product "
        "WHERE product_code LIKE '0305%' OR product_code LIKE '0306%' "
        "OR product_code LIKE '0307%' OR product_code LIKE '0308%' "
        "OR product_code LIKE '0309%' OR product_code LIKE '0312%' GROUP BY p ORDER BY p"))

print()
print('=== 3. 库内「双面胶」同名商品 ===')
print('  品名含 双面胶 =', q("SELECT product_code,category_id,product_name,specification "
                        "FROM product WHERE product_name LIKE ?", ('%双面胶%',)))

print()
print('=== 4. 结构自检（本批 36 行库存/辅助数量全 NULL，无算术校验行）===')
for no, code, name, spec, model, base, aux, stock, auxqty in ROWS:
    assert name in ('双面胶', '高粘双面胶'), 'ABORT: name row %s' % no
    assert base in ('件', '卷'), 'ABORT: base_unit row %s' % no
    assert spec and model and aux, 'ABORT: empty spec/model/aux row %s' % no
    assert stock is None and auxqty is None, 'ABORT: stock must be double NULL row %s' % no
    assert '\u3000' not in name + spec + model + aux, 'ABORT: full-width space row %s' % no
assert all('\uff08' not in r[4] for r in ROWS[:32]), 'ABORT: rows 1-32 must be pure ASCII model'
assert all(r[4].endswith('（央士）') for r in ROWS[32:]), 'ABORT: rows 33-36 tail'
assert [r[0] for r in ROWS] == list(range(1, 37)), 'ABORT: row_no sequence'
assert sum(1 for r in ROWS if r[2] == '高粘双面胶') == 4, 'ABORT: high-tack count'
assert sum(1 for r in ROWS if r[5] == '件') == 13, 'ABORT: 件 count'
assert sum(1 for r in ROWS if r[5] == '卷') == 23, 'ABORT: 卷 count'
assert ROWS[3][6] == '1件=6条' and ROWS[14][6] == '1件=756卷', 'ABORT: special aux_unit'
assert ROWS[34][4] == '6mm*24m*528r（央士）', 'ABORT: row35 model 24m'
assert all(r[4].endswith('r') or r[4].endswith('y') or r[4].endswith('（央士）')
           for r in ROWS), 'ABORT: model shape'
print('  36 行全部通过 | 品名 双面胶32 / 高粘双面胶4 | 单位 件13 / 卷23')
print('  特殊辅助单位 行4=%r 行15=%r' % (ROWS[3][6], ROWS[14][6]))
print('  行33 model bytes =', [hex(ord(c)) for c in ROWS[32][4]])
print('  行1  spec bytes  =', [hex(ord(c)) for c in ROWS[0][3]])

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
assert q('SELECT COUNT(*) FROM product')[0][0] + len(ROWS) == EXPECTED_TOTAL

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
    rs = list(con.execute('SELECT product_name,specification FROM %s WHERE product_name LIKE ?'
                          % t, ('%双面胶%',)))
    h = sum(1 for r in rs if match(r['product_name'], r['specification']))
    print('  %-26s %3d 行，插入前命中 %3d' % (t, len(rs), h))

print('  --- 历史单据里含 双面胶 的品名+规格分组（前 30 组）---')
seen = {}
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    for r in con.execute('SELECT product_name,specification FROM %s WHERE product_name LIKE ?'
                         % t, ('%双面胶%',)):
        k = (r['product_name'], r['specification'])
        seen[k] = seen.get(k, 0) + 1
for k, v in list(sorted(seen.items(), key=lambda x: (x[0][0], x[0][1] or '')))[:30]:
    print('      %-20s %-16s %d 行 | 当前回填 %r' % (k[0], k[1], v, match(k[0], k[1])))
print('  合计组数 =', len(seen), '，行数 =', sum(seen.values()))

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
