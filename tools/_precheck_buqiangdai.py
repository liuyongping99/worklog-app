# -*- coding: utf-8 -*-
"""补强带 5 行增量插入：只读预检（不写库）。"""
import sqlite3
import sys
import urllib.request

sys.path.insert(0, r'D:\WORKLOG-APP\tools')
from _buqiangdai_data import (CATEGORY_ID, CATEGORY_NAME, CATEGORY_CODE,
                              ROWS, BASELINE_TOTAL, EXPECTED_TOTAL,
                              BASELINE_CAT, EXPECTED_CAT,
                              EXPECTED_CODES, EXPECTED_SPECS, EXPECTED_MODELS,
                              EXPECTED_NAMES, EXPECTED_BASES, EXPECTED_AUXS,
                              EXPECTED_STOCKS, EXPECTED_AUXQS)

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [tuple(r) for r in con.execute(sql, args)]


print('=== 1. 节点信息（严格 category_id=53）===')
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
assert node['parent_id'] == 4 and node['level'] == 3, 'ABORT: parent/level mismatch'
assert not q('SELECT id FROM product_categories WHERE parent_id=?', (CATEGORY_ID,)), 'ABORT: has children'
assert con.execute('SELECT COUNT(*) FROM product WHERE category_id=?',
                   (CATEGORY_ID,)).fetchone()[0] == BASELINE_CAT, \
    'ABORT: node not empty / baseline drifted'
print('  兄弟节点 =', q('SELECT id,category_code,category_name FROM product_categories WHERE parent_id=4 ORDER BY sort_order'))

print()
print('=== 2. 5 个编号全库占用检查（必须全为 0）===')
codes = [r[1] for r in ROWS]
print('  清单编号（按行号，乱序）=', codes)
assert codes == EXPECTED_CODES, 'ABORT: code order must be 032001/032003/032004/032005/032002'
assert sorted(codes) == ['032001', '032002', '032003', '032004', '032005'], 'ABORT: code set'
assert len(set(codes)) == 5, 'ABORT: duplicate codes'
assert all(c.startswith(CATEGORY_CODE) for c in codes), 'ABORT: prefix mismatch'
occ = q('SELECT product_id,product_code,category_id,product_name,specification FROM product '
        'WHERE product_code IN (%s) ORDER BY product_code' % ','.join('?' * len(codes)), codes)
print('  已占用 =', occ)
assert not occ, 'ABORT: code collision, MUST NOT insert'
print('  0320 前缀现有编号 =', q("SELECT product_code FROM product WHERE product_code LIKE '0320%' ORDER BY product_code"))
assert q("SELECT COUNT(*) FROM product WHERE product_code LIKE '0320%'")[0][0] == 0, \
    'ABORT: 0320 prefix unexpectedly occupied'
print('  相邻前缀 0319/0320 行数 =',
      q("SELECT substr(product_code,1,4) p, COUNT(*) c FROM product "
        "WHERE product_code LIKE '0319%' OR product_code LIKE '0320%' GROUP BY p ORDER BY p"))

print()
print('=== 3. 库内同名/近似商品（必须为空）===')
for kw in ('%补强带%', '%补强%', '%180r%', '%110r%', '%7y%'):
    print('  品名/规格 LIKE %r =' % kw,
          q("SELECT product_code,category_id,product_name,specification,model "
            "FROM product WHERE product_name LIKE ? OR specification LIKE ? OR model LIKE ? "
            "ORDER BY product_code", (kw, kw, kw)))

print()
print('=== 4. 结构自检（本批 5 行）===')
for idx, (no, code, name, spec, model, base, aux, stock, auxqty) in enumerate(ROWS):
    assert no == idx + 1 and code == EXPECTED_CODES[idx], 'ABORT: row_no/code row %s' % no
    assert name == EXPECTED_NAMES[idx], 'ABORT: name row %s' % no
    assert spec == EXPECTED_SPECS[idx], 'ABORT: spec row %s' % no
    assert model == EXPECTED_MODELS[idx], 'ABORT: model row %s' % no
    assert base == EXPECTED_BASES[idx], 'ABORT: base_unit row %s' % no
    assert aux == EXPECTED_AUXS[idx], 'ABORT: aux_unit row %s' % no
    assert stock == EXPECTED_STOCKS[idx] and auxqty == EXPECTED_AUXQS[idx], 'ABORT: qty row %s' % no
    for s in (name, spec, model, base, aux, auxqty):
        if s is not None:
            assert '\u3000' not in s and ' ' not in s, 'ABORT: space in row %s: %r' % (no, s)
    assert stock is None and auxqty is None, 'ABORT: qty must both NULL row %s' % no
assert [r[3] for r in ROWS] == EXPECTED_SPECS
assert [r[4] for r in ROWS] == EXPECTED_MODELS
print('  规格清单 =', [r[3] for r in ROWS])
print('  型号清单 =', [r[4] for r in ROWS])
print('  库存/辅助数量 =', [(r[7], r[8]) for r in ROWS])
print('  行3 spec bytes =', [hex(ord(c)) for c in ROWS[2][3]])
print('  行1 model bytes =', [hex(ord(c)) for c in ROWS[0][4]])
print('  行5 model bytes =', [hex(ord(c)) for c in ROWS[4][4]])
print('  ⚠️ 编号按行号乱序（...032005/032002）按图原样，未排序')
print('  ⚠️ 型号 180r/110r 由同截图字符互证 dice=1.0000 定死，非 190g/108g')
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
print('  base_unit 现有 NULL 行 =', q('SELECT COUNT(*) FROM product WHERE base_unit IS NULL')[0][0])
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
    rs = list(con.execute("SELECT id,product_name,specification FROM %s "
                          "WHERE product_name LIKE '%%补强带%%' ORDER BY id" % t))
    print('  %-26s %3d 行，插入前命中 %3d' % (t, len(rs),
          sum(1 for r in rs if match(r['product_name'], r['specification']))))

print()
print('=== 7. product_units / 触发器 / 悬空外键 ===')
print('  product_units 相关 =', q(
    "SELECT id,product_name,spec_keyword,yards_per_piece,is_usingyardforcounting "
    "FROM product_units WHERE product_name LIKE ? OR spec_keyword LIKE ?",
    ('%补强带%', '%补强%')))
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
