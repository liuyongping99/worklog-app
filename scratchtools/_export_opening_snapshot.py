# -*- coding: utf-8 -*-
"""B0-0.2 期初存量存档 —— 在 DROP COLUMN 之前把 product 表的数量列导出成 CSV。

背景:
  2026-11-15 定案 —— product.stock_quantity / product.aux_quantity 要退役,
  数量改由「按仓库分列」的 product_stock 表承担(库存靠盘点起算,期初只存档不采用)。
  DROP COLUMN 不可逆,先把原始值落一份 CSV 存档。

本脚本 **只读数据库**,不写库,故不需要 WAL 备份。
  · 用一个读事务拿一致性快照(WAL 模式下不会被并发写打断)
  · 归档「全部 product 行」而不是只归档有存量的行 —— 零存量行删了也不疼,
    但「哪些 SKU 是零」本身是信息,归档要完整

用法:
  python tools/_export_opening_snapshot.py             # 演练:打印统计 + 样本,不出文件
  python tools/_export_opening_snapshot.py --apply     # 真写 CSV 到 D:\\BAK\\
  python tools/_export_opening_snapshot.py --apply --out D:\\BAK\\xxx.csv
"""
import os
import sys
import csv
import sqlite3
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'worklog.db')
DEFAULT_OUT_DIR = r'D:\BAK'

# 不是计量单位的基本单位(照抄 tools/stock_readiness_check.py 的白名单)
BAD_BASE_UNITS = ('元', '色', '床', '扎', '')

FIELDS = [
    'product_id', 'product_code', 'product_name', 'specification',
    'base_unit', 'aux_unit', 'stock_quantity', 'aux_quantity',
    'warehouse', 'stock_state', 'note',
]


def snapshot_rows(conn):
    """取一致性快照(读事务)。返回 (rows, meta)。"""
    c = conn.cursor()
    c.execute('BEGIN')          # WAL 下拿一致性读视图
    try:
        rows = [dict(r) for r in c.execute(
            'SELECT product_id, product_code, product_name, specification, '
            'base_unit, aux_unit, stock_quantity, aux_quantity '
            'FROM product ORDER BY product_id')]
        meta = {
            'total_products': c.execute('SELECT COUNT(*) n FROM product').fetchone()['n'],
            'has_stock_col': 'stock_quantity' in [x[1] for x in c.execute('PRAGMA table_info(product)')],
            'has_aux_qty_col': 'aux_quantity' in [x[1] for x in c.execute('PRAGMA table_info(product)')],
        }
        c.execute('COMMIT')
    except Exception:
        c.execute('ROLLBACK')
        raise
    return rows, meta


def classify(r):
    """返回 (stock_state, note)"""
    notes = []
    raw = r.get('stock_quantity')
    state = '零'
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        state = '空'
    else:
        try:
            f = float(raw)
            if f != 0:
                state = '有存量'
        except (TypeError, ValueError):
            state = '脏值'
            notes.append(f'stock_quantity 非数值:{raw!r}')
    if r.get('aux_quantity') not in (None, ''):
        notes.append('有 aux_quantity')
    base = (r.get('base_unit') or '').strip()
    if base in BAD_BASE_UNITS:
        notes.append(f'基本单位非法:{base!r}' if base else '基本单位为空')
    return state, ' / '.join(notes)


def build(rows):
    out = []
    for r in rows:
        state, note = classify(r)
        out.append({
            'product_id': r.get('product_id'),
            'product_code': r.get('product_code'),
            'product_name': r.get('product_name'),
            'specification': r.get('specification'),
            'base_unit': r.get('base_unit'),
            'aux_unit': r.get('aux_unit'),
            'stock_quantity': r.get('stock_quantity'),
            'aux_quantity': r.get('aux_quantity'),
            'warehouse': '芙蓉仓',
            'stock_state': state,
            'note': note,
        })
    return out


def report(data, meta):
    total = len(data)
    by_state = {}
    for d in data:
        by_state[d['stock_state']] = by_state.get(d['stock_state'], 0) + 1
    dirty = [d for d in data if d['stock_state'] == '脏值']
    bad_unit = [d for d in data if '基本单位非法' in d['note'] or '基本单位为空' in d['note']]
    aux_rows = [d for d in data if d['aux_quantity'] not in (None, '')]

    print('=' * 68)
    print('期初存量存档 —— product 表数量列快照')
    print('=' * 68)
    print(f'product 总行数        {meta["total_products"]}')
    print(f'stock_quantity 列     {"有" if meta["has_stock_col"] else "无(已 DROP?)"}')
    print(f'aux_quantity 列       {"有" if meta["has_aux_qty_col"] else "无(已 DROP?)"}')
    print(f'导出行数              {total}')
    print('\n-- 存量状态分布 --')
    for k, v in sorted(by_state.items(), key=lambda x: -x[1]):
        print(f'  {k:10} {v:5} 行')
    print(f'\n-- 需要留意的行 --')
    print(f'  脏值 stock_quantity : {len(dirty)} 行')
    for d in dirty:
        print(f'      product_id={d["product_id"]}  {d["product_name"]}  {d["specification"]}  -> {d["stock_quantity"]!r}')
    print(f'  基本单位非法/为空   : {len(bad_unit)} 行')
    for d in bad_unit:
        print(f'      product_id={d["product_id"]}  {d["product_name"]}  {d["specification"]}  base_unit={d["base_unit"]!r}')
    print(f'  有 aux_quantity     : {len(aux_rows)} 行')
    return dirty, bad_unit


def write_csv(data, out_path):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for d in data:
            w.writerow(d)
    # 读回自检:行数必须一致
    with open(out_path, 'r', newline='', encoding='utf-8-sig') as f:
        n = sum(1 for _ in csv.DictReader(f))
    assert n == len(data), f'读回行数 {n} != 内存行数 {len(data)}'
    return n


def main():
    apply = '--apply' in sys.argv
    out_path = None
    if '--out' in sys.argv:
        i = sys.argv.index('--out')
        out_path = sys.argv[i + 1]
    if not out_path:
        stamp = datetime.date.today().strftime('%Y%m%d')
        out_path = os.path.join(DEFAULT_OUT_DIR, f'opening_snapshot_{stamp}.csv')

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows, meta = snapshot_rows(conn)
    conn.close()

    data = build(rows)
    report(data, meta)

    print(f'\n输出路径: {out_path}')
    if not apply:
        print('>>> 演练模式,未写文件。确认无误后加 --apply 重跑。')
        return

    n = write_csv(data, out_path)
    size = os.path.getsize(out_path)
    print(f'>>> 已写出 {n} 行, {size} 字节')
    print(f'>>> 存档完成。这份 CSV 是 DROP COLUMN 的唯一退路,不要删。')


if __name__ == '__main__':
    main()
