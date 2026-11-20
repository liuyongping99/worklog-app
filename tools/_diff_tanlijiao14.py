# -*- coding: utf-8 -*-
"""弹力胶1.4 截图36行 vs 库内现状 只读差异分析（不写库）

Source: clipboard-2026-11-15T06-29-59-839Z-4cae0211.png
识读证据：tools/_crops_20261115_tanlijiao14/ 下 8x/12x/16x/20x/24x 特写
"""
import re
import sqlite3

DB = 'worklog.db'
CAT = 138

# (row, code, name, spec, model, base_unit, aux_unit, stock, aux_qty)
ROWS = [
    (1,  '02060101', '弹力胶白色',     '1.4*1.0*92y',   'RC1.4*0.9mm*84M', '码', '1支=92码', 4014,   '43支58码'),
    (2,  '02060102', '弹力胶白色',     '1.4*1.2*92y',   'RC1.4*1.2mm*84M', '码', '1支=92码', 57,     '57码'),
    (3,  '02060103', '弹力胶白色',     '1.4*1.5*92y',   'RC1.4*1.4mm*84M', '码', '1支=92码', 2942.7, '31支90.7码'),
    (4,  '02060104', '弹力胶白色',     '1.4*2.0*46y',   'RC1.4*1.9mm*42M', '码', '1支=46码', 438,    '9支24码'),
    (5,  '02060105', '弹力胶白色',     '1.4*2.2*46y',   'RC1.4*2.2mm*42M', '码', '1支=46码', 399.5,  '8支31.5码'),
    (6,  '02060126', '弹力胶白色',     '1.4*2.3*46y',   'RC1.4*2.3mm*42M', '码', '1支=46码', 46,     '1支'),
    (7,  '02060106', '弹力胶白色',     '1.4*2.5*46y',   'RC1.4*2.4mm*42M', '码', '1支=46码', 2619.5, '56支43.5码'),
    (8,  '02060107', '弹力胶白色',     '1.4*3.0*46y',   'RC1.4*2.9mm*42M', '码', '1支=46码', 3742.5, '81支16.5码'),
    (9,  '02060108', '弹力胶白色',     '1.4*3.5*46y',   'RC1.4*3.4mm*42M', '码', '1支=46码', 135,    '2支43码'),
    (10, '02060109', '弹力胶白色',     '1.4*4.0*46y',   'RC1.4*3.9mm*42M', '码', '1支=46码', 444.5,  '9支30.5码'),
    (11, '02060110', '弹力胶白色',     '1.4*4.5*46y',   'RC1.4*4.3mm*42M', '码', '1支=46码', 2,      '2码'),
    (12, '02060111', '弹力胶白色',     '1.4*5.0*46y',   'RC1.4*4.9mm*42M', '码', '1支=46码', 84.5,   '1支38.5码'),
    (13, '02060125', '弹力胶白色',     '1.4*6.0*46y',   'RC1.4*5.8mm*42M', '码', '1支=46码', 43,     '43码'),
    (14, '02060136', '弹力胶白色',     '1.4*7.0*46y',   'RC1.4*6.8mm*42M', '码', '1支=46码', None,   None),
    (15, '02060129', '弹力胶白色',     '1.4*8.0*23y',   'RC1.4*7.8mm*42M', '码', '1支=23码', 90,     '3支21码'),
    (16, '02060112', '弹力胶黑色',     '1.4*1.0*92y',   'RC1.4*0.9mm*84M', '码', '1支=92码', 7130,   '77支46码'),
    (17, '02060113', '弹力胶黑色',     '1.4*1.2*92y',   'RC1.4*1.2mm*84M', '码', '1支=92码', None,   None),
    (18, '02060114', '弹力胶黑色',     '1.4*1.5*92y',   'RC1.4*1.4mm*84M', '码', '1支=92码', 4971,   '54支3码'),
    (19, '02060115', '弹力胶黑色',     '1.4*2.0*46y',   'RC1.4*1.9mm*42M', '码', '1支=46码', 1150,   '25支'),
    (20, '02060116', '弹力胶黑色',     '1.4*2.2*46y',   'RC1.4*2.2mm*42M', '码', '1支=46码', 133,    '2支41码'),
    (21, '02060137', '弹力胶黑色',     '1.4*2.3*46y',   'RC1.4*2.3mm*42M', '码', '1支=46码', None,   None),
    (22, '02060117', '弹力胶黑色',     '1.4*2.5*46y',   'RC1.4*2.4mm*42M', '码', '1支=46码', 4444.5, '96支28.5码'),
    (23, '02060118', '弹力胶黑色',     '1.4*3.0*46y',   'RC1.4*2.9mm*42M', '码', '1支=46码', 4216,   '91支30码'),
    (24, '02060119', '弹力胶黑色',     '1.4*3.5*46y',   'RC1.4*3.4mm*42M', '码', '1支=46码', 372,    '8支4码'),
    (25, '02060120', '弹力胶黑色',     '1.4*4.0*46y',   'RC1.4*3.9mm*42M', '码', '1支=46码', 485,    '10支25码'),
    (26, '02060121', '弹力胶黑色',     '1.4*5.0*46y',   'RC1.4*4.9mm*42M', '码', '1支=46码', 3,      '3码'),
    (27, '02060122', '弹力胶黑色',     '1.4*6.0*46y',   'RC1.4*5.9mm*42M', '码', '1支=46码', 88,     '1支42码'),
    (28, '02060130', '弹力胶黑色',     '1.4*8.0*23y',   'RC1.4*7.8mm*21M', '码', '1支=23码', None,   None),
    (29, '02060128', '弹力胶黑色',     '1.4*10厘*23y',  'RC1.4*9.8mm*21M', '码', '1支=23码', None,   None),
    (30, '02060123', '弹力胶白色',     '1.4*3米*8厘',   None,              '张', '1张',      None,   None),
    (31, '02060133', '弹力胶黑色',     '1.4*3米*8厘',   None,              '张', '1张',      None,   None),
    (32, '02060124', '弹力胶白色',     '1.4*3米*9厘',   None,              '张', '1张',      6,      '6张'),
    (33, '02060127', '弹力胶黑色 片装','1.4*3米*10厘',  None,              '张', '1张',      None,   None),
    (34, '02060131', '弹力胶黑色',     '1.4*足足1.8*46y','RC1.4*1.8*42m',  '码', '1支=46码', None,   None),
    (35, '02060135', '弹力胶白色',     '1.4*足足1.8*46y','RC1.4*1.8*42m',  '码', '1支=46码', None,   None),
    (36, '02060132', '弹力胶黑色大码', '1.4*2.0*92y',   'RC1.4*1.9*84m',  '码', '1支=92码', 3128,   '34支'),
]


def rate_of(aux):
    m = re.match(r'1支=(\d+)码$', aux)
    if m:
        return int(m.group(1))
    if aux == '1张':
        return 1
    raise ValueError('unknown aux_unit %r' % aux)


def calc_stock(aux, auxq):
    rate = rate_of(aux)
    if aux == '1张':
        m = re.match(r'(\d+(?:\.\d+)?)张$', auxq)
        if not m:
            raise ValueError('bad 张 qty %r' % auxq)
        return float(m.group(1))
    m = re.match(r'^(?:(\d+)支)?(?:(\d+(?:\.\d+)?)码)?$', auxq)
    if not m or not (m.group(1) or m.group(2)):
        raise ValueError('bad 码 qty %r' % auxq)
    return int(m.group(1) or 0) * rate + float(m.group(2) or 0)


# 单一数据源：覆盖下面的一次性转录清单，保证「分析」与「写入」口径不漂移
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tanlijiao14_data import ROWS, calc_stock, EXISTING_CODES, NEW_CODES

print('=== 1. 清单与算术自检 ===')
non_null = 0
for r in ROWS:
    no, code, name, spec, model, base, aux, stock, auxq = r
    if stock is None:
        assert auxq is None, (no, 'stock NULL but auxq set')
        continue
    non_null += 1
    got = calc_stock(aux, auxq)
    assert abs(got - stock) < 1e-6, (no, code, got, stock, aux, auxq)
print('  36 rows, %d non-null stock rows, arithmetic ALL PASS' % non_null)
codes = [r[1] for r in ROWS]
assert len(codes) == 36 and len(set(codes)) == 36
print('  codes =', sorted(codes))
print('  missing in 02060101..37 =',
      sorted(set('020601%02d' % i for i in range(1, 38)) - set(codes)))

con = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
live = {x['product_code']: dict(x) for x in con.execute(
    'SELECT * FROM product WHERE category_id=?', (CAT,))}
print('\n=== 2. 库内现状 ===')
print('  cat138 rows =', len(live), '| codes =', sorted(live))
new_codes = [c for c in codes if c not in live]
gone_codes = sorted(set(live) - set(codes))
print('  截图新增（库中不存在）=', sorted(new_codes), len(new_codes))
print('  库中有而截图无 =', gone_codes)

FIELDS = [('product_name', 2), ('specification', 3), ('model', 4),
          ('base_unit', 5), ('aux_unit', 6), ('stock_quantity', 7),
          ('aux_quantity', 8)]
print('\n=== 3. 已有 %d 条逐字段差异 ===' % (len(codes) - len(new_codes)))
diff_count = {}
null_overwrite = []
stock_changed = []
for r in ROWS:
    if r[1] in new_codes:
        continue
    g = live[r[1]]
    ds = []
    for field, idx in FIELDS:
        want = r[idx]
        have = g[field]
        if field == 'stock_quantity' and want is not None and have is not None:
            same = abs(have - want) < 1e-6
        else:
            same = (have == want)
        if not same:
            ds.append((field, have, want))
            diff_count[field] = diff_count.get(field, 0) + 1
            if want is None and have is not None:
                null_overwrite.append((r[1], field, have))
            if field == 'stock_quantity':
                stock_changed.append((r[1], have, want))
    if ds:
        print('  %s (id=%s):' % (r[1], g['product_id']))
        for field, have, want in ds:
            print('     %-16s %r -> %r' % (field, have, want))
print('  差异字段计数 =', diff_count)
print('  「截图空白但要清空库内已有值」= ', null_overwrite)
print('  stock 变化行数 =', len(stock_changed))
print('  无任何差异的已有行 =', len(codes) - len(new_codes) - len(
    [1 for r in ROWS if r[1] not in new_codes and any(
        (live[r[1]][f] != r[i]) if f != 'stock_quantity' else
        (live[r[1]][f] is None or r[i] is None or abs(live[r[1]][f] - r[i]) > 1e-6)
        for f, i in FIELDS)]))

print('\n=== 4. 新增 9 条清单 ===')
for r in ROWS:
    if r[1] in new_codes:
        print('  row%-3d %s | %-14s | %-18s | %-20s | %s/%s | %s | %s' % (
            r[0], r[1], r[2], r[3], r[4] or '(空)', r[5], r[6],
            r[7] if r[7] is not None else '(空)', r[8] or '(空)'))

# --- 5. 历史单据编号回填命中率（更新前后） ---
def norm(s):
    return (s or '').replace(' ', '').replace('\u3000', '')


def build_lookup(rows_all):
    exact, nm = {}, {}
    for code, name, spec in rows_all:
        exact.setdefault((name, spec or ''), code)
        nm.setdefault((norm(name), spec or ''), code)
    return exact, nm


def match(exact, nm, name, spec):
    return (exact.get((name, spec)) or exact.get((name, ''))
            or nm.get((norm(name), spec)) or nm.get((norm(name), '')) or '')


all_before = [(x['product_code'], x['product_name'], x['specification'])
              for x in con.execute('SELECT product_code,product_name,specification FROM product')]
# 更新后：以 cat138 的 36 行替换
after = [t for t in all_before if t[0] not in live] + [
    (r[1], r[2], r[3]) for r in ROWS]
eb, nb = build_lookup(all_before)
ea, na = build_lookup(after)

print('\n=== 5. 历史单据里「弹力胶白色/黑色」回填命中率（更新前 -> 更新后） ===')
for t in ('shipping_records', 'inbound_records', 'loading_order_records'):
    recs = [tuple(x) for x in con.execute(
        "SELECT product_name, specification FROM %s "
        "WHERE product_name LIKE '%%弹力胶%%'" % t)]
    b = sum(1 for n, s in recs if match(eb, nb, n or '', s or ''))
    a = sum(1 for n, s in recs if match(ea, na, n or '', s or ''))
    print('  %-24s total=%3d  before=%3d  after=%3d' % (t, len(recs), b, a))
    if a < b:
        lost = {}
        for n, s in recs:
            cb, ca = match(eb, nb, n or '', s or ''), match(ea, na, n or '', s or '')
            if cb and not ca:
                lost[(n, s, cb)] = lost.get((n, s, cb), 0) + 1
        print('     新丢失命中:', lost)

print('\n=== 6. 基线 ===')
for tb in ('product', 'product_categories', 'shipping_records', 'inbound_records',
           'loading_order_records', 'product_units', 'voice_phrase_mapping'):
    print('  %-24s %s' % (tb, con.execute('SELECT COUNT(*) FROM %s' % tb).fetchone()[0]))
print('  integrity =', con.execute('PRAGMA integrity_check').fetchone()[0])
print('  fk violations =', len(list(con.execute('PRAGMA foreign_key_check'))))
print('  updated_at of cat138 =', [tuple(x) for x in con.execute(
    'SELECT DISTINCT updated_at FROM product WHERE category_id=?', (CAT,))])
con.close()
print('\nDONE (READ ONLY)')
