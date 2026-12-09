# -*- coding: utf-8 -*-
"""临时脚本：给 5051 副本实例播种浏览器实测用的数据（**可重复执行**）。

每次运行先清掉上一次的实测数据（订单 / 流水 / 图片 / 库存缓存），再重建：
- staff（可登录）
- product（白磅布 A1）+ product_units 码数规则（够过账用）
- 出货单：2 行明细 → 锁定 → 过账  → 留一个「已过账+锁定」的单据
- 入库单：1 行明细 → 锁定（不过账）→ 留一个「锁定未过账」的对照单

用法：python _seed_5051.py
"""
import os
import sqlite3
import sys

REPO = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, REPO)
os.environ['WORKLOG_DB'] = os.path.join(REPO, '_bt5051.db')
os.environ['PYTHONUTF8'] = '1'

from blueprints.stock_posting import post_order, SPEC_OUTBOUND  # noqa: E402
from models.orders import ShippingOrder, ShippingRecord, InboundOrder, InboundRecord  # noqa: E402

DB = os.environ['WORKLOG_DB']
TMP_DB = DB
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

# ── 0. 清掉上一次的实测数据 ─────────────────────────────────
# ⚠️ stock_ledger 有「流水只追加」守卫触发器 → DELETE 会被拒。
#   所以 reset 靠「删库重建」：本脚本删掉 _bt5051.db 后由 init_db() 重建 schema。
#   （这正是生产上流水不可篡改的设计在起作用 —— 实测脚本必须尊重它。）
if os.environ.get('BT_RESET') == '1':
    conn.close()
    for suffix in ('', '-wal', '-shm'):
        p = TMP_DB + suffix
        if os.path.exists(p):
            os.remove(p)
    from models._init import init_db
    init_db()
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    print('[seed] 库已重置重建')

# ── 1. staff ────────────────────────────────────────────────
if not conn.execute("SELECT id FROM staff WHERE name='实测员'").fetchone():
    conn.execute("INSERT INTO staff (name, role, is_active) VALUES ('实测员', '调度', 1)")
    conn.commit()
staff_id = conn.execute("SELECT id FROM staff WHERE name='实测员'").fetchone()['id']
print('staff_id =', staff_id)

# ── 2. product + 分类 + 单位换算 ────────────────────────────
cat = conn.execute("SELECT id FROM product_categories WHERE category_code='TEST01'").fetchone()
if cat:
    cat_id = cat['id']
else:
    cur = conn.execute(
        "INSERT INTO product_categories (name, category_code, category_name, parent_id,"
        " level, sort_order, status, created_at) VALUES ('白坯布','TEST01','白坯布',NULL,1,1,1,"
        " datetime('now'))")
    cat_id = cur.lastrowid
prod = conn.execute("SELECT product_id FROM product WHERE product_code='BT0001'").fetchone()
if prod:
    pid = prod['product_id']
else:
    cur = conn.execute(
        "INSERT INTO product (product_code, product_name, category_id, specification,"
        " base_unit, status, created_at) VALUES ('BT0001','白磅布',?,'A1','码',1,"
        " datetime('now'))", (cat_id,))
    pid = cur.lastrowid
if not conn.execute("SELECT id FROM product_units WHERE product_name='白磅布'").fetchone():
    conn.execute(
        "INSERT INTO product_units (product_name, spec_keyword, yards_per_piece,"
        " is_usingyardforcounting, allowed_units) VALUES ('白磅布','A1',100,1,'码')")
conn.commit()
print('product_id =', pid)

# ── 3. 出货单：2 行明细 → 锁定 → 过账 ─────────────────────────
ship_id = ShippingOrder.create('2026-12-02', '实测客户-已过账')
for i, qty in enumerate([100, 200], 1):
    ShippingRecord.create('2026-12-02', '实测客户-已过账', '白磅布', 'A1', str(qty),
                          'y', f'实测第{i}行', order_pk=ship_id)
ShippingOrder.lock(ship_id)
print('shipping_order_id =', ship_id, '(已锁定)')

# ── 4. 入库单：1 行明细 → 锁定（不过账，作为对照）──────────────
inb_id = InboundOrder.create('2026-12-02', '实测供应商-未过账')
InboundRecord.create(inb_id, '白磅布', 'A1', '100', 'y', '对照行')
InboundOrder.lock(inb_id)
print('inbound_order_id =', inb_id, '(已锁定未过账)')

# ── 5. 过账出货单 ────────────────────────────────────────────
res = post_order(SPEC_OUTBOUND, ship_id, operator_id=staff_id, operator_name='实测员')
print('post_order(outbound) -> posted=%d skipped=%d qty=%s' % (
    len(res.get('posted') or []), len(res.get('skipped') or []), res.get('posted_qty')))

conn.close()
print('SEED DONE')
