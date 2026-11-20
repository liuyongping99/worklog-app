# -*- coding: utf-8 -*-
"""杂胶续页 24 行增量插入：只读预检（不写库）"""
import re
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _zajiao2_data import CATEGORY_ID, CATEGORY_CODE, ROWS, BASELINE_TOTAL, EXPECTED_TOTAL

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
con = sqlite3.connect(DB, uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=26）===')
node = dict(con.execute('SELECT * FROM product_categories WHERE id=?', (CATEGORY_ID,)).fetchone())
print(' ', node)
print('  子节点 =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=?',
                     (CATEGORY_ID,)))
print('  直属商品数 =', con.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                                  (CATEGORY_ID,)).fetchone()[0])
print('  现有编号 =', [r[0] for r in q(
    'SELECT product_code FROM product WHERE category_id=? ORDER BY product_id', (CATEGORY_ID,))])
cats = [dict(r) for r in con.execute('SELECT * FROM product_categories ORDER BY id')]
by_id = {r['id']: r for r in cats}
parts, cur = [], node
while cur:
    parts.append('%s(%s)' % (cur['category_name'], cur['id']))
    cur = by_id.get(cur['parent_id']) if cur['parent_id'] else None
print('  路径 =', ' / '.join(reversed(parts)))
assert node['category_code'] == CATEGORY_CODE, 'ABORT: category code mismatch'
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS), 'ABORT: code prefix mismatch'

print()
print('=== 2. 24 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes)
print('  连续 =', codes == ['%06d' % n for n in range(20135, 20159)])
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 24, 'ABORT: duplicate code in list'

print()
print('=== 3. 其它分类同名「杂胶」商品（一行都不能动）===')
print(' ', q("SELECT category_id,COUNT(*) FROM product WHERE category_id<>? "
             "AND product_name LIKE '%杂胶%' GROUP BY category_id", (CATEGORY_ID,)))

print()
print('=== 4. 算术自检：辅助单位 1码 -> ypp=1，库存 = 辅助数量数值 ===')
ok = blank = 0
for no, code, name, spec, model, base, aux, stock, auxqty in ROWS:
    assert aux == '1码', 'ABORT: aux_unit not 1码 at row %s' % no
    if stock is None:
        assert auxqty is None, 'ABORT: partial NULL at row %s' % no
        blank += 1
        continue
    m = re.match(r'^(\d+(?:\.\d+)?)码$', auxqty)
    assert m, 'ABORT: aux_qty format at row %s: %r' % (no, auxqty)
    assert abs(float(m.group(1)) - float(stock)) < 1e-9, \
        'ABORT: arithmetic mismatch at row %s: %r vs %r' % (no, stock, auxqty)
    ok += 1
print('  有值行 %d / %d 全部自洽，双 NULL 行 %d' % (ok, ok + blank, blank))
assert ok + blank == 24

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


for scope, where in [("品名='杂胶'", "product_name='杂胶'"),
                     ("品名 LIKE '%杂胶%'", "product_name LIKE '%杂胶%'")]:
    tot = hit = 0
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rs = list(con.execute('SELECT product_name,specification FROM %s WHERE %s' % (t, where)))
        h = sum(1 for r in rs if match(r['product_name'], r['specification']))
        tot += len(rs)
        hit += h
        print('  %-24s %-26s %3d 行，命中 %3d' % (scope, t, len(rs), h))
    print('  %-24s 合计 %d 行，命中 %d，未命中 %d' % (scope, tot, hit, tot - hit))

print('  --- 本次新增规格在历史单据中的出现次数 ---')
specs = [r[3] for r in ROWS]
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    hits = q("SELECT product_name,specification,COUNT(*) FROM %s "
             "WHERE product_name='杂胶' AND specification IN (%s) "
             "GROUP BY product_name,specification ORDER BY specification"
             % (t, ','.join('?' * len(specs))), specs)
    print('   ', t, '命中规格组', len(hits), '，行数', sum(r[2] for r in hits))
    for r in hits:
        print('      ', r)

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 杂胶相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE '%杂胶%' ORDER BY id"))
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
