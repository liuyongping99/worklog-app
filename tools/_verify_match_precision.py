# -*- coding: utf-8 -*-
"""匹配精度复验 —— 逐条检查「非 L1 命中」的行是不是真匹配。

背景(2026-11-16):
  匹配级联放宽(双向去空格 / 规格缩写唯一解)能多救几十行,但**放宽口径 = 批量错配的风险**。
  库存错了没人会发现 —— 所以每次改级联后都要跑这个脚本,人工过一遍新命中的行。

  同类教训:中间口径曾用「同名任一行」兜底,多出 130 行 —— 实测 113/130 是「猜」的,
  候选 SKU 数 1~96 不等。这 130 行已全部退回「待人工」。

用法:
  python tools/_verify_match_precision.py
  → 打印每种「非 L1 命中」模式的行数、入库品名/规格 → 命中的 product 品名/规格/单位,
    并标注差异类型(仅空格 / 仅7P前缀 / ⚠差异较大),以及折算失败的行。
"""
import os
import sys
import sqlite3
import collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'worklog.db')
sys.path.insert(0, ROOT)
from blueprints.inventory_engine import (build_product_index, resolve_product,   # noqa: E402
                                        convert_to_base_unit, norm_unit, sq, strip_7p)

conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
c = conn.cursor()

products = list(c.execute('SELECT product_id, product_code, product_name, specification, '
                           'base_unit, aux_unit FROM product'))
index = build_product_index(products)
unit_map = collections.defaultdict(list)
for u in c.execute('SELECT product_name, spec_keyword, yards_per_piece FROM product_units'):
    unit_map[u['product_name']].append(dict(u))
piece_map = collections.defaultdict(list)
for x in c.execute('SELECT product_name, spec_keyword, units_per_piece, target_unit FROM piece_conversions'):
    piece_map[x['product_name']].append(dict(x))

rows = list(c.execute('SELECT id, product_name, specification, quantity, unit FROM inbound_records'))

groups = collections.defaultdict(lambda: [0, None, None])
for r in rows:
    p, how = resolve_product(r['product_name'], r['specification'], None, index)
    if how in ('L2-去空格', 'L4b-规格前缀唯一解', 'L4c-品名唯一解'):
        key = (how, r['product_name'], r['specification'],
               p['product_name'] if p else '(未匹配)', p['specification'] if p else '',
               p['base_unit'] if p else '', p['aux_unit'] if p else '')
        g = groups[key]
        g[0] += 1
        g[1] = r['unit']
        g[2] = p['product_id'] if p else None

print('=' * 100)
print(f'非 L1 命中合计 {sum(v[0] for v in groups.values())} 行 / {len(groups)} 个模式')
print('=' * 100)
suspicious = 0
for (how, iname, ispec, pname, pspec, base, aux), (n, unit, pid) in sorted(
        groups.items(), key=lambda x: -x[1][0]):
    a, b = sq(iname), sq(pname)
    if a != b:
        if strip_7p(a) == b:
            flag = '差异=仅7P前缀'
        elif strip_7p(a).replace('环保', '') == b.replace('环保', ''):
            flag = '差异=仅环保字样'
        else:
            flag = '⚠ 差异较大'
            suspicious += 1
    else:
        flag = '品名一致'
    diff_spec = ''
    if sq(ispec) != sq(pspec):
        diff_spec = f'  规格差异: {ispec!r}→{pspec!r}'
    print(f'  {n:3}行 [{how}] {iname!r}/{ispec!r} → {pname!r}/{pspec!r} '
          f'base={base!r} aux={aux!r} 单位={unit} pid={pid}  [{flag}]{diff_spec}')

print('\n' + '=' * 100)
print('折算失败的行(匹配到了 SKU 但折不出来)')
print('=' * 100)
for r in rows:
    p, how = resolve_product(r['product_name'], r['specification'], None, index)
    if p is None:
        continue
    ok, factor, code, text = convert_to_base_unit(float(r['quantity']), r['unit'], p, unit_map, piece_map)
    if not ok:
        print(f"  折算失败 id={r['id']} {r['product_name']!r}/{r['specification']!r} "
              f"{r['quantity']}{r['unit']} → pid={p['product_id']} base={p['base_unit']!r} "
              f"aux={p['aux_unit']!r} :: {text}")

print('\n' + '=' * 100)
print('入库单位=支 的行:匹配到的 product 有没有「支→码」规则')
print('=' * 100)
n_rule = n_none = n_unmatched = 0
for r in rows:
    if norm_unit(r['unit']) != '支':
        continue
    p, how = resolve_product(r['product_name'], r['specification'], None, index)
    if p is None:
        n_unmatched += 1
        print(f"    未匹配 {r['product_name']!r}/{r['specification']!r}")
        continue
    ok, factor, code, text = convert_to_base_unit(float(r['quantity']), r['unit'], p, unit_map, piece_map)
    if ok:
        n_rule += 1
    else:
        n_none += 1
    print(f"    {'有规则' if ok else '无规则'} {r['product_name']!r}/{r['specification']!r} → "
          f"pid={p['product_id']} {p['product_name']!r}/{p['specification']!r} "
          f"aux={p['aux_unit']!r} factor={factor}")
print(f'  → 有规则 {n_rule} / 无规则 {n_none} / 未匹配 {n_unmatched}')

print('\n' + '=' * 100)
if suspicious:
    print(f'⚠️ 有 {suspicious} 个模式的品名差异较大 —— 请人工确认是否错配')
else:
    print('✅ 所有非 L1 命中的品名差异都只是「空格」或「7P 前缀」,无明显错配')

print('\n' + '=' * 100)
print('同名同规格重复 SKU 检查(订单明细表没有 product_code 列 → 重复键必须作废)')
print('=' * 100)
dup = collections.defaultdict(list)
for p in products:
    dup[(p['product_name'] or '', p['specification'] or '')].append(p)
multi = {k: v for k, v in dup.items() if len(v) > 1}
print(f'product 总行 {len(products)} / 不同 (品名,规格) 组合 {len(dup)} / 重复组合 {len(multi)}')
hit_any = 0
for (n, s), rs in sorted(multi.items(), key=lambda x: -len(x[1])):
    hits = list(c.execute(
        'SELECT COUNT(*) n FROM inbound_records WHERE product_name=? AND specification IS ?', (n, s)))
    cnt = hits[0]['n'] if hits else 0
    hit_any += cnt
    print(f"\n  ▸ {n!r} / {s!r} → {len(rs)} 个 SKU,入库命中 {cnt} 行")
    for r in rs:
        print(f"      pid={r['product_id']} code={r['product_code']} base={r['base_unit']!r}")
if not multi:
    print('  ✅ 没有重复键')
elif hit_any == 0:
    print(f'\n  ✅ 重复键入库命中 0 行 → 当前基线不受影响')
    print('  ⚠️ 但将来 15P/21P 建档后必然会出现 → 引擎「重复键作废」规则是唯一防线')
else:
    print(f'\n  ⚠️ 有 {hit_any} 行入库命中重复键 → 这些行会走 L5 待人工(引擎已作废该键)')

print('\n  -- 同名兄弟行(按编号排序;用编码序列推「是不是规格串行」) --')
for (n, s), rs in sorted(multi.items()):
    print(f"\n    ▸ {n!r} / {s!r}")
    for x in c.execute("SELECT product_id, product_code, specification, model, aux_unit, "
                       "stock_quantity FROM product WHERE product_name=? ORDER BY product_code", (n,)):
        mark = '  ★撞车' if (x['specification'] or '') == s else ''
        print(f"       {x['product_code']}  pid={x['product_id']:5}  "
              f"规格={x['specification'] or '(空)':<16}  型号={x['model'] or '(空)':<16}  "
              f"换算={x['aux_unit'] or '(空)':<28} 存量={x['stock_quantity']}{mark}")

conn.close()
