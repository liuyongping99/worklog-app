# -*- coding: utf-8 -*-
"""白胶 2 行增量插入：只读预检（不写库）"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _baijiao_data import CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, ROWS, BASELINE_TOTAL, EXPECTED_TOTAL

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
con = sqlite3.connect(DB, uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=42）===')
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
print('  兄弟节点 =', q('SELECT id,category_code,category_name FROM product_categories '
                    'WHERE parent_id=? ORDER BY sort_order,id', (node['parent_id'],)))
assert node['category_code'] == CATEGORY_CODE, 'ABORT: category code mismatch'
assert node['category_name'] == CATEGORY_NAME, 'ABORT: category name mismatch'
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS), 'ABORT: code prefix mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'

print()
print('=== 2. 2 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes)
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 2, 'ABORT: duplicate code in list'
print('  0305 前缀全库占用 =', q("SELECT product_code,category_id,product_name FROM product "
                              "WHERE product_code LIKE '0305%' ORDER BY product_code"))
print('  0306 前缀（上一批电油，仅作对照）=',
      q("SELECT product_code,category_id,product_name FROM product "
        "WHERE product_code LIKE '0306%' ORDER BY product_code"))
assert q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0305%'")[0][0] == 0, \
    'ABORT: 0305 prefix unexpectedly occupied'

print()
print('=== 3. 库内「原胶」/「白胶」同名商品 ===')
print('  品名含 原胶 =', q("SELECT product_code,category_id,product_name,specification "
                       "FROM product WHERE product_name LIKE '%原胶%'"))
print('  品名含 白胶 =', q("SELECT product_code,category_id,product_name FROM product "
                       "WHERE product_name LIKE '%白胶%' GROUP BY category_id"))

print()
print('=== 4. 结构 + 算术自检（库存以基本单位「桶」计）===')
ok = blank = 0
for no, code, name, spec, model, base, aux, stock, auxqty in ROWS:
    assert name == '原胶' and base == '桶' and spec == model, 'ABORT: constant cols row %s' % no
    assert '\u3000' not in name + spec + model + aux, 'ABORT: full-width space row %s' % no
    if stock is None:
        assert auxqty is None, 'ABORT: partial NULL at row %s' % no
        blank += 1
        continue
    assert auxqty == '14桶' and stock == 14, 'ABORT: valued row mismatch %s' % no
    assert int(auxqty.replace('桶', '')) == stock, 'ABORT: 桶数 != 库存 row %s' % no
    ok += 1
print('  可校验 %d 行全部自洽（14桶 -> 库存 14）| 双 NULL %d 行 | 合计 %d'
      % (ok, blank, ok + blank))
assert ok == 1 and blank == 1 and ok + blank == 2
assert ROWS[0][6] == '1桶=10kg' and ROWS[1][6] == '1桶', 'ABORT: aux_unit strings'
print('  r1 aux bytes =', [hex(ord(c)) for c in ROWS[0][6]])
print('  r1 spec/model bytes =', [hex(ord(c)) for c in ROWS[0][3]])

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


for scope, where in [("品名='原胶'", "product_name='原胶'"),
                     ("品名 LIKE '%原胶%'", "product_name LIKE '%原胶%'"),
                     ("品名 LIKE '%白胶%'", "product_name LIKE '%白胶%'")]:
    tot = hit = 0
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rs = list(con.execute('SELECT product_name,specification FROM %s WHERE %s' % (t, where)))
        h = sum(1 for r in rs if match(r['product_name'], r['specification']))
        tot += len(rs)
        hit += h
        print('  %-24s %-26s %3d 行，命中 %3d' % (scope, t, len(rs), h))
    print('  %-24s 合计 %d 行，命中 %d，未命中 %d' % (scope, tot, hit, tot - hit))

print('  --- 历史单据里含 原胶/白胶 的品名+规格（前 30 组）---')
seen = {}
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    for r in con.execute("SELECT product_name,specification FROM %s "
                         "WHERE product_name LIKE '%%原胶%%' OR product_name LIKE '%%白胶%%'" % t):
        k = (r['product_name'], r['specification'])
        seen[k] = seen.get(k, 0) + 1
for k, v in list(sorted(seen.items(), key=lambda x: (x[0][0], x[0][1] or '')))[:30]:
    print('      %-20s %-16s %d 行' % (k[0], k[1], v))
print('  合计组数 =', len(seen), '，行数 =', sum(seen.values()))

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 原胶/白胶 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE '%原胶%' OR product_name LIKE '%白胶%' "
    "OR spec_keyword LIKE '%原胶%' OR spec_keyword LIKE '%白胶%' ORDER BY id"))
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
