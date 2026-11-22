"""阶段 9 实测结果核对(副本库 _stage9_live.db)。

用法: python tools\_stage9_live_verify.py
"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
db = ROOT / '_stage9_live.db'
conn = sqlite3.connect(str(db))
conn.row_factory = sqlite3.Row
ok = True


def show(title, rows):
    print('\n=== ' + title + ' ===')
    for r in rows:
        print('   ', dict(r))


show('stock_ledger(全部)',
     conn.execute('SELECT id,biz_type,uniq_key,product_id,quantity,unit,raw_quantity,'
                  'raw_unit,factor,is_reversal,order_pk,occurred_at,balance_after '
                  'FROM stock_ledger ORDER BY id').fetchall())

show('stock_postings(全部)',
     conn.execute('SELECT id,biz_type,order_pk,status,posted_count,posted_qty,'
                  'skipped_count,note FROM stock_postings ORDER BY id').fetchall())

show('product_stock',
     conn.execute('SELECT warehouse_id,product_id,quantity,is_tracking '
                  'FROM product_stock ORDER BY id').fetchall())

show('订单锁定状态',
     conn.execute('SELECT id,customer,is_locked FROM shipping_orders WHERE id=1476').fetchall())

show('audit_log(阶段9相关)',
     conn.execute("SELECT id,action,entity_type,entity_id,created_at FROM audit_log "
                  "WHERE action IN ('stock_post','stock_reverse','lock_order','unlock_order') "
                  "ORDER BY id").fetchall())

# ── 勾稽:流水累计 + 种子 == 余额(容差 1e-6) ─────────────────────
# ⚠️ **种子**说明:_stage9_live_prep.py 为了让浏览器实测能看到「当前余额/扣后余额」,
#    直接往 product_stock 灌了一批期初余额(50 / 1 / 1 / 1 / 1)。
#    这批种子**绕过流水**,所以「缓存 vs 流水累计」必然差一个种子值 —— 那是
#    测试夹具的构造,不是过账逻辑的 bug。真实系统里期初余额走盘点/归零。
#    下面把种子减掉再比,才能看出过账路径本身对不对。
SEEDS = {907: 50.0, 558: 1.0, 444: 1.0, 436: 1.0, 1631: 1.0}

print('\n=== 余额勾稽(缓存 == 流水累计 + 种子,容差 1e-6) ===')
for r in conn.execute('SELECT warehouse_id, product_id, quantity FROM product_stock'):
    s = conn.execute('SELECT COALESCE(SUM(quantity),0) FROM stock_ledger '
                     'WHERE warehouse_id=? AND product_id=?',
                     (r['warehouse_id'], r['product_id'])).fetchone()[0]
    seed = SEEDS.get(int(r['product_id']), 0.0)
    expect = float(s) + seed
    diff = abs(expect - float(r['quantity']))
    flag = 'OK ' if diff <= 1e-6 else 'MISMATCH'
    if diff > 1e-6:
        ok = False
    print(f'   {flag} 仓{r["warehouse_id"]} SKU{r["product_id"]}: '
          f'流水={s} + 种子={seed} 期望={expect} 实际={r["quantity"]} 差={diff:g}')

conn.close()
sys.exit(0 if ok else 1)
