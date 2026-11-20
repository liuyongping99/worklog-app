# -*- coding: utf-8 -*-
"""过账就绪度体检 —— 统计入库明细按「SKU 匹配级联 + 折算到 base_unit」的可过账率。

只读,不写库。

算法全部在 blueprints/inventory_engine.py(B1 批次产出),本文件只负责
取数 + 统计 + 报告 —— 保证「体检口径」和「上线后的过账口径」是同一套代码。

匹配级联 / 折算优先级 见 blueprints/inventory_engine.py 模块 docstring。

用法:
  python tools/stock_readiness_check.py            # 汇总
  python tools/stock_readiness_check.py --detail   # 附带明细样本
"""
import os
import sys
import sqlite3
import collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'worklog.db')
sys.path.insert(0, ROOT)

from blueprints.inventory_engine import (          # noqa: E402
    build_product_index, resolve_product, convert_to_base_unit,
    norm_unit, REASON_NO_PRODUCT,
)


def load(conn):
    c = conn.cursor()
    products = list(c.execute(
        'SELECT product_id, product_code, product_name, specification, '
        'base_unit, aux_unit FROM product'))
    unit_map = collections.defaultdict(list)
    for u in c.execute('SELECT product_name, spec_keyword, yards_per_piece FROM product_units'):
        unit_map[u['product_name']].append(dict(u))
    piece_map = collections.defaultdict(list)
    for x in c.execute('SELECT product_name, spec_keyword, units_per_piece, target_unit '
                        'FROM piece_conversions'):
        piece_map[x['product_name']].append(dict(x))
    return build_product_index(products), unit_map, piece_map


def main():
    detail = '--detail' in sys.argv
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    index, unit_map, piece_map = load(conn)

    has_code = 'product_code' in [x[1] for x in c.execute('PRAGMA table_info(inbound_records)')]
    code_expr = 'product_code' if has_code else 'NULL AS product_code'
    rows = list(c.execute(
        f'SELECT id, order_pk, product_name, specification, quantity, unit, {code_expr} '
        'FROM inbound_records'))

    stat = collections.Counter()
    reason_counter = collections.Counter()
    miss_names = collections.Counter()
    miss_rows = []
    samples = []
    hit_by_name = collections.Counter()

    for r in rows:
        name, spec = r['product_name'] or '', r['specification'] or ''
        p, how = resolve_product(name, spec, r['product_code'], index)
        if p is None:
            stat['无解(待人工)'] += 1
            miss_names[name] += 1
            if len(miss_rows) < 200:
                miss_rows.append((r['id'], name, spec, r['quantity'], r['unit']))
            continue
        stat[f'匹配:{how}'] += 1
        hit_by_name[p['product_name']] += 1
        try:
            qty = float(r['quantity'])
        except (TypeError, ValueError):
            stat['数量非法'] += 1
            continue
        if qty <= 0:
            stat['数量非法'] += 1
            continue
        ok, factor, code, text = convert_to_base_unit(
            qty, r['unit'], p, unit_map, piece_map)
        if not ok:
            stat['折算失败'] += 1
            reason_counter[f'{norm_unit(r["unit"])}→{norm_unit(p["base_unit"]) or "(空)"} | {text}'] += 1
            if detail and len(samples) < 30:
                samples.append((r['id'], name, spec, r['quantity'], r['unit'], text))
            continue
        stat['✅ 可过账'] += 1

    total = len(rows)
    orders = c.execute('SELECT COUNT(DISTINCT order_pk) n FROM inbound_records').fetchone()['n']

    print('=' * 68)
    print('过账就绪度体检  (SKU 匹配级联 + 折算到 base_unit)')
    print('=' * 68)
    print(f'入库明细 {total} 行 / {orders} 张单')
    print(f'inbound_records.product_code 列: {"有" if has_code else "无(还没加)"}')
    print()
    for k, v in sorted(stat.items(), key=lambda x: -x[1]):
        print(f'  {k:24} {v:5} 行  ({v * 100 // total}%)')
    ok = stat.get('✅ 可过账', 0)
    print(f'\n  → 可过账率 {ok * 100 / total:.1f}%   ({ok}/{total})')
    manual = total - ok
    print(f'  → 需人工处理 {manual} 行 ({manual * 100 / total:.1f}%)')

    print('\n-- 折算失败原因 TOP10 --')
    for k, v in reason_counter.most_common(10):
        print(f'  {v:5} 行  {k}')

    print('\n-- 待人工的品名 TOP20 --')
    for name, v in miss_names.most_common(20):
        print(f'  {v:5} 行  {name}')

    if detail:
        print('\n-- 待人工明细样本(前 40) --')
        for m in miss_rows[:40]:
            print('  ', m)
        if samples:
            print('\n-- 折算失败明细样本 --')
            for s in samples:
                print('  ', s)

    conn.close()


if __name__ == '__main__':
    main()
