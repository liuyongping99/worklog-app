# -*- coding: utf-8 -*-
"""库存余额对账（阶段 1.5 / ⭐A1）。

校验三件事(主方案 §3.9 A1):
  ① 逐 (仓, SKU)  `abs(product_stock.quantity − SUM(stock_ledger.quantity)) < 1e-6`
                   —— 缓存余额必须能由流水**完全重算**
  ② `balance_after` 逐笔链连续
                   —— 上一笔 balance_after + 本笔 quantity == 本笔 balance_after
  ③ `occurred_at` 非空 —— A4 要求业务日期不得留空

⚠️ 容差口径:数量与余额都是 REAL,而 `支→码` 走 36.5/46/92、`件→张` 走 5818/7 这类
非整系数 → 逐笔累加与 SUM(ledger) 不严格相等(实测 300 笔入 + 300 笔红冲:
逐笔余额偏 -3.58e-12)。**一律用 1e-6 容差,禁止 `== 0`。**

────────────────────────── 安全边界 ──────────────────────────
· **默认演练**:只打印差异,不写库。
· `--apply` 只做一件事:**以流水为准,重算并回写 `product_stock.quantity`**。
  缓存是派生值、流水是真值源(A1),所以这是「重建缓存」不是「改账」。
· **`--apply` 绝不改历史流水** —— `stock_ledger` 上有 A3 禁改触发器
  (trg_stock_ledger_no_update / no_delete),而且改了流水就等于毁账。
  `balance_after` 链断、`occurred_at` 为空 → **只报告,不可修**。
· 修流水/补列的唯一合法路径 = 写一条 quantity 取负的**红字流水**(冲销)。

用法:
    python tools/verify_stock_balance.py             # 演练:汇总报告
    python tools/verify_stock_balance.py --detail    # 演练 + 逐条差异明细
    python tools/verify_stock_balance.py --apply     # 重算 product_stock 缓存(改库前请先 WAL 备份)
"""
import argparse
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, 'worklog.db')

TOL = 1e-6  # ⭐容差,禁止改成精确相等


def _connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn, name):
    return conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def check_cache_vs_ledger(conn):
    """① 缓存余额 vs 流水累计。返回差异明细列表。"""
    rows = conn.execute('''
        SELECT ps.warehouse_id, ps.product_id, ps.quantity AS cache_qty,
               COALESCE(l.s, 0) AS ledger_qty,
               p.product_name, p.specification
        FROM product_stock ps
        LEFT JOIN (SELECT warehouse_id, product_id, SUM(quantity) s
                   FROM stock_ledger GROUP BY warehouse_id, product_id) l
               ON l.warehouse_id = ps.warehouse_id AND l.product_id = ps.product_id
        LEFT JOIN product p ON p.product_id = ps.product_id
        ORDER BY ps.warehouse_id, ps.product_id
    ''').fetchall()

    diffs = []
    for r in rows:
        delta = float(r['cache_qty']) - float(r['ledger_qty'])
        if abs(delta) > TOL:
            diffs.append({
                'kind': 'cache_mismatch',
                'warehouse_id': r['warehouse_id'],
                'product_id': r['product_id'],
                'label': f"{r['product_name'] or '?'} / {r['specification'] or ''}",
                'cache_qty': float(r['cache_qty']),
                'ledger_qty': float(r['ledger_qty']),
                'delta': delta,
            })
    return diffs


def check_orphan_ledger(conn):
    """①b 流水里有、缓存里没有的 (仓,SKU) —— 说明 ensure() 没跑或 SKU 被删。"""
    rows = conn.execute('''
        SELECT l.warehouse_id, l.product_id, SUM(l.quantity) s,
               p.product_name, p.specification
        FROM stock_ledger l
        LEFT JOIN product_stock ps
               ON ps.warehouse_id = l.warehouse_id AND ps.product_id = l.product_id
        LEFT JOIN product p ON p.product_id = l.product_id
        WHERE ps.id IS NULL
        GROUP BY l.warehouse_id, l.product_id
        ORDER BY l.warehouse_id, l.product_id
    ''').fetchall()
    return [{
        'kind': 'orphan_ledger',
        'warehouse_id': r['warehouse_id'],
        'product_id': r['product_id'],
        'label': f"{r['product_name'] or '?'} / {r['specification'] or ''}",
        'ledger_qty': float(r['s']),
        'delta': float(r['s']),
    } for r in rows]


def check_balance_chain(conn):
    """② balance_after 逐笔链连续。返回问题列表。"""
    problems = []
    rows = conn.execute('''
        SELECT id, warehouse_id, product_id, quantity, balance_after, uniq_key, biz_type
        FROM stock_ledger
        ORDER BY warehouse_id, product_id, id
    ''').fetchall()

    prev = {}
    missing = 0
    for r in rows:
        key = (r['warehouse_id'], r['product_id'])
        ba = r['balance_after']
        if ba is None:
            missing += 1
            prev.pop(key, None)   # 链断了,后面重新起算
            continue
        ba = float(ba)
        if key in prev:
            expect = prev[key] + float(r['quantity'])
            if abs(expect - ba) > TOL:
                problems.append({
                    'kind': 'chain_break',
                    'warehouse_id': r['warehouse_id'],
                    'product_id': r['product_id'],
                    'label': f"ledger id={r['id']} {r['biz_type']} {r['uniq_key']}",
                    'expect': expect,
                    'actual': ba,
                    'delta': expect - ba,
                })
        prev[key] = ba
    return problems, missing


def check_occurred_at(conn):
    """③ occurred_at 非空。返回问题列表。"""
    rows = conn.execute('''
        SELECT id, warehouse_id, product_id, biz_type, uniq_key, occurred_at, created_at
        FROM stock_ledger
        WHERE occurred_at IS NULL OR TRIM(occurred_at) = ''
        ORDER BY id
    ''').fetchall()
    return [{
        'kind': 'occurred_at_empty',
        'warehouse_id': r['warehouse_id'],
        'product_id': r['product_id'],
        'label': f"ledger id={r['id']} {r['biz_type']} {r['uniq_key']}",
        'created_at': r['created_at'],
    } for r in rows]


def apply_cache_rebuild(conn, diffs):
    """以流水为准重算 product_stock.quantity(只改缓存,不动流水)。"""
    fixed = 0
    for d in diffs:
        if d['kind'] != 'cache_mismatch':
            continue
        conn.execute(
            'UPDATE product_stock SET quantity = ?, '
            "updated_at = datetime('now','localtime') "
            'WHERE warehouse_id = ? AND product_id = ?',
            (float(d['ledger_qty']), d['warehouse_id'], d['product_id']),
        )
        fixed += 1
    conn.commit()
    return fixed


def main():
    ap = argparse.ArgumentParser(description='库存余额对账(阶段 1.5 / A1)')
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--detail', action='store_true', help='打印逐条差异明细')
    ap.add_argument('--apply', action='store_true',
                    help='以流水为准重算 product_stock 缓存(⚠️ 改库,先 WAL 备份)')
    args = ap.parse_args()

    db_path = os.path.abspath(args.db)
    if not os.path.exists(db_path):
        print(f'库不存在: {db_path}')
        return 2

    conn = _connect(db_path)
    for t in ('product_stock', 'stock_ledger'):
        if not _table_exists(conn, t):
            print(f'缺表 {t} —— 先跑 init_db()')
            conn.close()
            return 2

    print(f'库存余额对账: {db_path}')
    print(f'容差: {TOL}  (REAL 累加必然有微小漂移,禁止 == 0)')
    print('模式: ' + ('⚠️ --apply(会写库,只重算缓存,不改流水)' if args.apply else '演练(只读,不写库)'))
    print('-' * 72)

    cache_diffs = check_cache_vs_ledger(conn)
    orphans = check_orphan_ledger(conn)
    chain, missing_ba = check_balance_chain(conn)
    occurred = check_occurred_at(conn)

    total_ledger = conn.execute('SELECT COUNT(*) n FROM stock_ledger').fetchone()['n']
    total_cache = conn.execute('SELECT COUNT(*) n FROM product_stock').fetchone()['n']
    print(f'流水 {total_ledger} 条 · 缓存行 {total_cache} 条')

    # ①
    if cache_diffs:
        print(f'[1] 缓存 vs 流水累计: ❌ {len(cache_diffs)} 处不一致')
        if args.detail:
            for d in cache_diffs:
                print(f"    仓{d['warehouse_id']} #{d['product_id']} {d['label']}: "
                      f"缓存 {d['cache_qty']} vs 流水 {d['ledger_qty']} (差 {d['delta']:.9f})")
    else:
        print('[1] 缓存 vs 流水累计: ✅ 一致')

    # ①b
    if orphans:
        print(f'[1b] 孤儿流水(有流水无缓存行): ❌ {len(orphans)} 处')
        if args.detail:
            for d in orphans:
                print(f"    仓{d['warehouse_id']} #{d['product_id']} {d['label']}: 流水累计 {d['ledger_qty']}")
    else:
        print('[1b] 孤儿流水: ✅ 无')

    # ②
    if chain:
        print(f'[2] balance_after 链连续: ❌ {len(chain)} 处断裂')
        if args.detail:
            for d in chain:
                print(f"    仓{d['warehouse_id']} #{d['product_id']} {d['label']}: "
                      f"应为 {d['expect']:.9f},实际 {d['actual']:.9f} (差 {d['delta']:.9f})")
    else:
        print(f'[2] balance_after 链连续: ✅ 连续'
              + (f'(另有 {missing_ba} 笔未写 balance_after,无法勾稽)' if missing_ba else ''))

    # ③
    if occurred:
        print(f'[3] occurred_at 非空: ❌ {len(occurred)} 处为空')
        if args.detail:
            for d in occurred:
                print(f"    仓{d['warehouse_id']} #{d['product_id']} {d['label']} "
                      f"(记账于 {d['created_at']})")
    else:
        print('[3] occurred_at 非空: ✅ 全部有值')

    print('-' * 72)

    if args.apply:
        if not cache_diffs:
            print('--apply: 缓存与流水一致,无需重算')
        else:
            fixed = apply_cache_rebuild(conn, cache_diffs)
            print(f'--apply: 已按流水重算 {fixed} 行 product_stock.quantity')
            print('  ⚠️ 只改了缓存;**没有动任何流水**(A3 触发器也拦着)')
        if chain or occurred:
            print('  ⚠️ 链断 / occurred_at 为空的流水**不可修** —— 流水只追加,'
                  '改错只能写红字冲销流水')
        conn.close()
        return 0

    conn.close()

    problems = len(cache_diffs) + len(orphans) + len(chain) + len(occurred)
    if problems:
        print(f'对账未通过:{problems} 个问题(演练模式,未改任何数据)')
        return 1
    print('对账通过:0 差异')
    return 0


if __name__ == '__main__':
    sys.exit(main())
