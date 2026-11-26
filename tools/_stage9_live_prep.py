"""阶段 9 浏览器实测 · 副本库数据准备（只动 _stage9_live.db）。

在临时副本库里挑「明细能匹配到 product 表」的出货单/装柜单,并给相关 SKU
灌初始库存 + 打开 is_tracking,让浏览器实测能看到「当前余额 / 扣减后余额」
以及负数标红。**生产库 worklog.db 完全不动。**

用法: python tools/_stage9_live_prep.py
"""
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE_DB = ROOT / '_stage9_live.db'


def q(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def pick_order(conn, order_table, record_table, label):
    """找一张未锁定、且至少 1 行明细能按 (品名,规格) 精确匹配到 product 的单。"""
    rows = q(conn, f'SELECT * FROM {order_table} WHERE is_locked = 0 ORDER BY date DESC, id DESC')
    for o in rows:
        o = dict(o)
        recs = q(conn, f'SELECT * FROM {record_table} WHERE order_pk = ? ORDER BY sort_order', (o['id'],))
        if not recs:
            continue
        hits = []
        for r in recs:
            r = dict(r)
            p = q(conn,
                  'SELECT product_id, product_name, specification, base_unit '
                  'FROM product WHERE product_name = ? AND specification = ? '
                  'ORDER BY product_id LIMIT 1',
                  (r.get('product_name'), r.get('specification') or ''))
            if p:
                hits.append((r, dict(p[0])))
        if hits:
            print(f'[{label}] 选中单 id={o["id"]} date={o.get("date")} '
                  f'customer={o.get("customer")} warehouse_id={o.get("warehouse_id")} '
                  f'明细 {len(recs)} 行 / 命中 {len(hits)} 行')
            for r, p in hits:
                print(f'    - {p["product_id"]:>5} {p["product_name"]} | {p["specification"]} '
                      f'| 数量={r.get("quantity")} {r.get("unit")} | base_unit={p["base_unit"]}')
            return o, hits
    print(f'[{label}] 没找到合适的单')
    return None, []


def main():
    if not LIVE_DB.exists():
        print('副本库不存在,先跑 _stage9_live_server.py')
        return 1
    conn = sqlite3.connect(str(LIVE_DB))
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _qty_compat import qty_mode, to_storage
    fixed = qty_mode(conn)
    try:
        conn.execute('PRAGMA foreign_keys = ON')
        wids = [dict(r) for r in q(conn, 'SELECT * FROM warehouses ORDER BY id')]
        print('仓库:', [(w['id'], w['name']) for w in wids])

        so, shits = pick_order(conn, 'shipping_orders', 'shipping_records', '出货')
        lo, lhits = pick_order(conn, 'loading_orders', 'loading_order_records', '装柜')
        if not so or not lo:
            return 2

        # 给命中 SKU 灌初始库存: 第一个 SKU 给足量, 第二个给少量(测负数)
        all_hits = shits + lhits
        seen = set()
        idx = 0
        for r, p in all_hits:
            pid = int(p['product_id'])
            if pid in seen:
                continue
            seen.add(pid)
            idx += 1
            # 第 2 个 SKU 只给 1 单位 → 扣减后必然变负
            qty = 50.0 if idx == 1 else 1.0
            stored = to_storage(qty, fixed)
            conn.execute(
                'INSERT INTO product_stock (warehouse_id, product_id, quantity, is_tracking) '
                'VALUES (1, ?, ?, 1) '
                'ON CONFLICT(warehouse_id, product_id) DO UPDATE SET quantity = ?, is_tracking = 1',
                (pid, stored, stored))
            print(f'  灌库存 pid={pid} {p["product_name"]}|{p["specification"]} qty={qty} tracking=1'
                  + (f' (物理 {stored})' if fixed else ''))

        # 出货单仓库统一设成默认仓
        conn.execute('UPDATE shipping_orders SET warehouse_id = 1 WHERE id = ?', (so['id'],))
        conn.execute('UPDATE loading_orders SET warehouse_id = 1 WHERE id = ?', (lo['id'],))
        # isolation_level=None → autocommit,无需 COMMIT
        print()
        print('== 实测入口 ==')
        print(f'出货单 id={so["id"]}  -> /shipping-records')
        print(f'装柜单 id={lo["id"]}  -> /loading-orders')
        print('测试账号: 先在 /login 选一个身份')
        # 找一个在职人员当操作员
        staff = q(conn, 'SELECT id, name, role FROM staff WHERE is_active = 1 ORDER BY id LIMIT 5')
        print('可登录人员:', [(s['id'], s['name'], s['role']) for s in staff])
    finally:
        conn.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
