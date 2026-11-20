# -*- coding: utf-8 -*-
"""PP板 30 行增量插入：只读预检（不写库）"""
import re
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _ppban_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE, ROWS,
                         BASELINE_TOTAL, EXPECTED_TOTAL, SHARED_MODEL,
                         NAME_PIAN, NAME_CHONG, NAME_PLAIN)

DB = 'file:D:/WORKLOG-APP/worklog.db?mode=ro'
con = sqlite3.connect(DB, uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=73）===')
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
assert all(r[1].startswith(CATEGORY_CODE) for r in ROWS), 'ABORT: code prefix mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'

print()
print('=== 2. 30 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号 =', codes)
print('  排序后连续 060201..060230 =',
      sorted(codes) == ['%06d' % n for n in range(60201, 60231)])
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
assert len(set(codes)) == 30, 'ABORT: duplicate code in list'
assert sorted(codes) == ['%06d' % n for n in range(60201, 60231)], 'ABORT: code range'
print('  0602%% 前缀现存行数 =', q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0602%'")[0][0])

print()
print('=== 3. 其它分类同名「PP板」商品（一行都不能动）===')
print(' ', q("SELECT category_id,COUNT(*) FROM product WHERE category_id<>? "
             "AND product_name LIKE '%PP板%' GROUP BY category_id", (CATEGORY_ID,)))
print('  兄弟节点 PE板(72) 商品数 =', q('SELECT COUNT(*) FROM product WHERE category_id=72')[0][0])

print()
print('=== 4. 算术自检：1张 -> 1:1；1支=50kg -> 支数×50 + 散kg ===')


def parse_zhang(auxqty):
    m = re.match(r'^(\d+(?:\.\d+)?)张$', auxqty)
    assert m, 'ABORT: 张 aux_qty format %r' % auxqty
    return float(m.group(1))


def parse_kg(auxqty):
    """返回 支数×50 + 散kg；支持 '1支' / '5kg' / '6.5kg' / '1支0.1kg'"""
    m = re.match(r'^(?:(\d+)支)?(?:(\d+(?:\.\d+)?)kg)?$', auxqty)
    assert m and (m.group(1) or m.group(2)), 'ABORT: kg aux_qty format %r' % auxqty
    return int(m.group(1) or 0) * 50 + float(m.group(2) or 0)


ok = blank = 0
cnt_zhang = cnt_kg = 0
for no, code, name, spec, model, base, aux, stock, auxqty in ROWS:
    assert base in ('kg', '张', '件'), 'ABORT: base_unit row %s' % no
    if stock is None:
        assert auxqty is None, 'ABORT: partial NULL at row %s' % no
        blank += 1
        continue
    if aux == '1张':
        val = parse_zhang(auxqty)
        cnt_zhang += 1
    elif aux == '1支=50kg':
        val = parse_kg(auxqty)
        cnt_kg += 1
    else:
        raise AssertionError('ABORT: unexpected aux with value at row %d: %r' % (no, aux))
    assert abs(val - float(stock)) < 1e-9, \
        'ABORT: arithmetic mismatch at row %s: %r vs %r' % (no, stock, auxqty)
    ok += 1
print('  可校验 %d 行全部自洽 | 双 NULL %d 行 | 合计 %d'
      % (ok, blank, ok + blank))
print('  其中 1张 %d 行 / 1支=50kg %d 行' % (cnt_zhang, cnt_kg))
assert ok == 18 and blank == 12 and ok + blank == 30
assert cnt_zhang == 14 and cnt_kg == 4

print()
print('=== 5. 结构断言：括号写法 / 共用型号 / 编号乱序 ===')
print('  行1-16,21-23 半角品名 =', sum(1 for r in ROWS if r[2] == NAME_PIAN))
print('  行17-20 无括号品名   =', sum(1 for r in ROWS if r[2] == NAME_PLAIN))
print('  行24-30 全角品名     =', sum(1 for r in ROWS if r[2] == NAME_CHONG))
print('  共用型号行数         =', sum(1 for r in ROWS if r[4] == SHARED_MODEL))
print('  型号 NULL 行数       =', sum(1 for r in ROWS if r[4] is None))
print('  基本单位分布         =', {u: sum(1 for r in ROWS if r[5] == u) for u in ('张', 'kg', '件')})
print('  辅助单位分布         =', {u: sum(1 for r in ROWS if r[6] == u)
                                  for u in ('1张', '1支=50kg', '1件', '1kg')})
assert sum(1 for r in ROWS if r[2] == NAME_PIAN) == 19
assert sum(1 for r in ROWS if r[2] == NAME_PLAIN) == 4
assert sum(1 for r in ROWS if r[2] == NAME_CHONG) == 7
assert sum(1 for r in ROWS if r[4] == SHARED_MODEL) == 19
assert sum(1 for r in ROWS if r[4] is None) == 7
assert ROWS[17][4] == '1' and ROWS[17][3] == '1.0', 'ABORT: row18 spec/model'
assert ROWS[22][3] == '0.6环保片装', 'ABORT: row23 spec'
assert [r[1] for r in ROWS[23:]] == ['060224', '060226', '060225', '060227',
                                     '060229', '060228', '060230'], 'ABORT: code disorder'
for r in ROWS:
    for s in (r[2], r[3], r[4] or ''):
        assert '\u3000' not in s, 'ABORT: full-width space in row %d' % r[0]
print('  NAME_PIAN  bytes =', [hex(ord(c)) for c in NAME_PIAN])
print('  NAME_CHONG bytes =', [hex(ord(c)) for c in NAME_CHONG])
print('  SHARED_MODEL bytes =', [hex(ord(c)) for c in SHARED_MODEL])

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
assert q('SELECT COUNT(*) FROM product')[0][0] == BASELINE_TOTAL, 'ABORT: baseline total drift'
assert q('SELECT COUNT(*) FROM product')[0][0] + len(ROWS) == EXPECTED_TOTAL

print()
print('=== 7. 下游历史单据回填基线（插入前）===')
norm = lambda s: (s or '').replace(' ', '').replace('\u3000', '')
exact, nm = {}, {}
for p in con.execute('SELECT product_code,product_name,specification FROM product'):
    exact.setdefault((p['product_name'], p['specification'] or ''), p['product_code'])
    nm.setdefault((norm(p['product_name']), p['specification'] or ''), p['product_code'])


def match(name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


for scope, where in [("品名='PP板'", "product_name='PP板'"),
                     ("品名 LIKE '%PP板%'", "product_name LIKE '%PP板%'")]:
    tot = hit = 0
    for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
        rs = list(con.execute('SELECT product_name,specification FROM %s WHERE %s' % (t, where)))
        h = sum(1 for r in rs if match(r['product_name'], r['specification']))
        tot += len(rs)
        hit += h
        print('  %-24s %-26s %3d 行，命中 %3d' % (scope, t, len(rs), h))
    print('  %-24s 合计 %d 行，命中 %d，未命中 %d' % (scope, tot, hit, tot - hit))

print('  --- 历史单据里所有含 PP板 的品名+规格（前 30 组）---')
seen = {}
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    for r in con.execute("SELECT product_name,specification FROM %s "
                         "WHERE product_name LIKE '%%PP板%%'" % t):
        seen[(r['product_name'], r['specification'])] = seen.get(
            (r['product_name'], r['specification']), 0) + 1
for k, v in list(sorted(seen.items(), key=lambda x: (x[0][0], x[0][1] or '')))[:30]:
    print('      %-20s %-16s %d 行' % (k[0], k[1], v))
print('  合计组数 =', len(seen), '，行数 =', sum(seen.values()))

print()
print('=== 8. product_units / 触发器 / 悬空外键 ===')
print('  product_units PP 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE '%PP%' OR spec_keyword LIKE '%PP%' ORDER BY id"))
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
