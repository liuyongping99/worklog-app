# -*- coding: utf-8 -*-
"""方案 B 落地后的副本回归验证：stock_posting_skips 不再跨业务串单。

修复前（本脚本 2026-11-28 上午的实测结果）：
  造一条 outbound 的未解决跳过行 → 查装柜单同 id 的状态得到 skipped=1、
  pending 少 1；装柜单点过账还会把出货单那条待办误销（resolved=1）。

修复后：所有按 order_pk 的查询 / 回写都 JOIN stock_postings 按 biz_type 隔离。

⚠️ 全程不写生产库 —— 用 sqlite backup 复制到临时文件，
   所有 INSERT/UPDATE 只发生在副本上，结束即删除。任一断言失败退出码 1。
"""
import os
import sqlite3
import sys
import tempfile

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, r'D:\WORKLOG-APP')

from blueprints import stock_posting as sp
from models.inventory import StockPostingSkip

SRC = r'D:\WORKLOG-APP\worklog.db'
fd, DRILL = tempfile.mkstemp(prefix='worklog_skips_drill_', suffix='.db')
os.close(fd)

src = sqlite3.connect('file:' + SRC.replace('\\', '/') + '?mode=ro', uri=True)
dst = sqlite3.connect(DRILL)
src.backup(dst)
dst.close()
src.close()
print('副本:', DRILL)
FAILS = []


def check(label, got, expect):
    ok = got == expect
    print(f'   {label}: {got} (期望 {expect}) → ' + ('✅' if ok else '❌'))
    if not ok:
        FAILS.append(label)


def conn():
    c = sqlite3.connect(DRILL)
    c.row_factory = sqlite3.Row
    c.isolation_level = None
    return c


c = conn()
pair = c.execute('''
    SELECT l.id AS oid,
           (SELECT MIN(id) FROM shipping_records WHERE order_pk = l.id) AS s_rid,
           (SELECT MIN(id) FROM loading_order_records WHERE order_pk = l.id) AS l_rid
    FROM loading_orders l
    WHERE EXISTS (SELECT 1 FROM shipping_orders s WHERE s.id = l.id)
      AND EXISTS (SELECT 1 FROM shipping_records WHERE order_pk = l.id)
      AND EXISTS (SELECT 1 FROM loading_order_records WHERE order_pk = l.id)
    ORDER BY l.id DESC LIMIT 1
''').fetchone()
if not pair:
    raise SystemExit('没找到同 id 的冲突组合，终止')
X, S_RID, L_RID = int(pair['oid']), int(pair['s_rid']), int(pair['l_rid'])
print(f'冲突组合: order_pk={X} | 出货明细 id={S_RID} / 装柜明细 id={L_RID}')

# 造「出货单 X 有一行未入账(no_product)」；装柜单 X 什么都没做
c.execute('PRAGMA foreign_keys=OFF')
pid = c.execute(
    "INSERT INTO stock_postings (biz_type, order_pk, warehouse_id, posted_at, "
    "operator_id, operator_name, status, posted_count, posted_qty, skipped_count, note) "
    "VALUES ('outbound', ?, 1, datetime('now','localtime'), 0, 'drill', 'posted', 0, 0, 1, '演练')",
    (X,)).lastrowid
skip_id = c.execute(
    "INSERT INTO stock_posting_skips (posting_id, order_pk, record_id, product_name, "
    "specification, raw_quantity, raw_unit, reason_code, reason_text, resolved, created_at) "
    "VALUES (?, ?, ?, '演练缺货品', '', '1', '码', 'no_product', '匹配不到商品', 0, "
    "datetime('now','localtime'))",
    (pid, X, S_RID)).lastrowid
c.commit()
print(f'已在副本插入: stock_postings.id={pid}(outbound) / skips.id={skip_id}')

# 让状态函数读副本（_tx_conn 每次返回新连接，调用方会 close，故用文件副本）
_orig = sp._tx_conn
sp._tx_conn = conn
try:
    print('\n=== 1. 状态查询不再串单 ===')
    bulk = sp.get_stock_status_bulk([X], spec=sp.SPEC_LOADING)[X]
    check('装柜单批量状态 skipped', bulk['skipped'], 0)
    single = sp.get_stock_status(X, spec=sp.SPEC_LOADING)
    check('装柜单弹框状态 skipped', single['counts']['skipped'], 0)
    outb = sp.get_stock_status_bulk([X], spec=sp.SPEC_OUTBOUND)[X]
    check('出货单批量状态 skipped', outb['skipped'], 1)
finally:
    sp._tx_conn = _orig

print('\n=== 2. 补过账回写不再误销他单待办 ===')
mc = conn()
mc.execute('BEGIN IMMEDIATE')
changed = StockPostingSkip.mark_resolved_by_record(
    'loading', X, [L_RID, S_RID], conn=mc)
mc.execute('COMMIT')
row = mc.execute('SELECT resolved FROM stock_posting_skips WHERE id=?', (skip_id,)).fetchone()
mc.close()
check('装柜视角 UPDATE 影响行数', changed, 0)
check('出货单待办仍 resolved', row[0], 0)

mc = conn()
mc.execute('BEGIN IMMEDIATE')
changed = StockPostingSkip.mark_resolved_by_record(
    'outbound', X, [S_RID], conn=mc)
mc.execute('COMMIT')
row = mc.execute('SELECT resolved FROM stock_posting_skips WHERE id=?', (skip_id,)).fetchone()
mc.close()
check('出货视角 UPDATE 影响行数', changed, 1)
check('出货单待办已 resolved', row[0], 1)

print('\n=== 3. JOIN 分区本身（把演练数据恢复成未解决态）===')
c.execute('UPDATE stock_posting_skips SET resolved = 0 WHERE id = ?', (skip_id,))
c.commit()
c2 = conn()
for biz, expect in ((sp.SPEC_LOADING.biz_type, 0), (sp.SPEC_OUTBOUND.biz_type, 1)):
    n = c2.execute(
        'SELECT COUNT(*) FROM stock_posting_skips s '
        'JOIN stock_postings p ON p.id = s.posting_id '
        'WHERE p.biz_type = ? AND s.order_pk = ? AND s.resolved = 0',
        (biz, X)).fetchone()[0]
    check(f'{biz} 视角未解决跳过行', n, expect)
c2.close()

c.close()
os.remove(DRILL)
print('\n副本已删除，生产库零写入。')
print('结论:', '全部通过 ✅' if not FAILS else '存在失败 ❌ ' + ', '.join(FAILS))
sys.exit(1 if FAILS else 0)
