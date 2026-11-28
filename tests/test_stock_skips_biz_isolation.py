# -*- coding: utf-8 -*-
"""2026-11-28 · stock_posting_skips 跨业务隔离回归测试。

背景：三类订单表 id 各自独立自增（出货单 #58 与装柜单 #58 是两张单），
而 skips 表没有 biz_type。修复前所有按 order_pk 的查询 / 回写都会串单：
  · 装柜页读到出货单的跳过行 → 徽章与「当日已过账」统计虚高
  · 装柜单点过账 → 把出货单的待办误销（resolved=1），真实数据污染
修复：JOIN stock_postings 取已有的 biz_type 按业务隔离（零 DDL）。

⚠️ 跑在 worklog_test.db（conftest 从生产库复制一份），必须串行跑 pytest。
"""
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _conn():
    from models import DB_PATH
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def _collided_order_pk(c):
    """找一个出货单 / 装柜单同 id、且两边都有明细的真实组合。

    ⚠️ 必须排除空单（如装柜 #59 央士）—— 它没有明细，复现不了串单。
    """
    row = c.execute(
        'SELECT l.id AS oid FROM loading_orders l '
        'JOIN shipping_orders s ON s.id = l.id '
        'WHERE EXISTS (SELECT 1 FROM loading_order_records lr WHERE lr.order_pk = l.id) '
        '  AND EXISTS (SELECT 1 FROM shipping_records sr WHERE sr.order_pk = l.id) '
        'ORDER BY l.id DESC LIMIT 1').fetchone()
    assert row is not None, '测试库缺少「同 id 且两边都有明细」的组合，无法复现串单'
    return int(row['oid'])


def _seed_batch(c, biz_type, order_pk, record_id):
    """造一个批次 + 一条未解决跳过行，返回 (posting_id, skip_id)。"""
    pid = c.execute(
        "INSERT INTO stock_postings (biz_type, order_pk, warehouse_id, posted_at, "
        "operator_id, operator_name, status, posted_count, posted_qty, skipped_count, note) "
        "VALUES (?, ?, 1, datetime('now','localtime'), 0, 'pytest', 'posted', 0, 0, 1, '回归测试')",
        (biz_type, order_pk)).lastrowid
    sid = c.execute(
        "INSERT INTO stock_posting_skips (posting_id, order_pk, record_id, product_name, "
        "specification, raw_quantity, raw_unit, reason_code, reason_text, resolved, created_at) "
        "VALUES (?, ?, ?, '回归缺货品', '', '1', '码', 'no_product', '匹配不到商品', 0, "
        "datetime('now','localtime'))",
        (pid, order_pk, record_id)).lastrowid
    return pid, sid


@pytest.fixture
def collided():
    """同 id 的出货 / 入库单各留一条待办，装柜单什么都没有；用完显式清理。"""
    c = _conn()
    X = _collided_order_pk(c)
    # 用装柜单真实存在的明细 id —— 修复前它会被出货单的跳过行「借用」，
    # 单笔装柜状态就会多报 1 行未入账。
    rid = c.execute(
        'SELECT MIN(id) FROM loading_order_records WHERE order_pk = ?',
        (X,)).fetchone()[0]
    assert rid is not None, '找不到可用于串单的明细 id'
    out_pid, out_sid = _seed_batch(c, 'outbound', X, int(rid))
    in_pid, in_sid = _seed_batch(c, 'inbound', X, -900002)
    c.commit()
    try:
        yield {'order_pk': X, 'out_rid': int(rid), 'in_rid': -900002,
               'out_skip': out_sid, 'in_skip': in_sid}
    finally:
        c.execute('DELETE FROM stock_posting_skips WHERE id IN (?, ?)', (out_sid, in_sid))
        c.execute('DELETE FROM stock_postings WHERE id IN (?, ?)', (out_pid, in_pid))
        c.commit()
        c.close()


def test_bulk_status_isolated(collided):
    """列表页批量状态：三类业务各自只看到自己的跳过行。"""
    from blueprints import stock_posting as sp
    X = collided['order_pk']
    loading = sp.get_stock_status_bulk([X], spec=sp.SPEC_LOADING)[X]
    outbound = sp.get_stock_status_bulk([X], spec=sp.SPEC_OUTBOUND)[X]
    inbound = sp.get_stock_status_bulk([X], spec=sp.SPEC_INBOUND)[X]
    assert loading['skipped'] == 0, '装柜单不该看到别的业务跳过行'
    assert outbound['skipped'] == 1
    assert inbound['skipped'] == 1


def test_single_status_isolated(collided):
    """弹框单笔状态：同口径隔离，不能凭空多出「N 行未扣减」。"""
    from blueprints import stock_posting as sp
    st = sp.get_stock_status(collided['order_pk'], spec=sp.SPEC_LOADING)
    assert st['counts']['skipped'] == 0


def test_mark_resolved_does_not_touch_other_biz(collided):
    """补过账回写：装柜单不能销掉出货 / 入库单的待办；出货单只销自己的。"""
    from models.inventory import StockPostingSkip
    X = collided['order_pk']
    c = _conn()
    try:
        changed = StockPostingSkip.mark_resolved_by_record(
            'loading', X, [collided['out_rid'], collided['in_rid']], conn=c)
        c.commit()
        assert changed == 0, '装柜单过账不该销掉其它业务的待办'
        rows = {r['id']: r['resolved'] for r in c.execute(
            'SELECT id, resolved FROM stock_posting_skips WHERE id IN (?, ?)',
            (collided['out_skip'], collided['in_skip']))}
        assert rows == {collided['out_skip']: 0, collided['in_skip']: 0}

        changed = StockPostingSkip.mark_resolved_by_record(
            'outbound', X, [collided['out_rid']], conn=c)
        c.commit()
        assert changed == 1
        rows = {r['id']: r['resolved'] for r in c.execute(
            'SELECT id, resolved FROM stock_posting_skips WHERE id IN (?, ?)',
            (collided['out_skip'], collided['in_skip']))}
        assert rows == {collided['out_skip']: 1, collided['in_skip']: 0}
    finally:
        c.close()


def test_list_by_order_isolated_and_requires_biz_type(collided):
    """模型层按业务查询；缺 biz_type 必须显式报错，不接受隐式回退。"""
    from models.inventory import StockPostingSkip
    X = collided['order_pk']
    assert StockPostingSkip.list_by_order('loading', X) == []
    assert [r['id'] for r in StockPostingSkip.list_by_order('outbound', X)] == [collided['out_skip']]
    assert StockPostingSkip.list_by_order('inbound', X, resolved=0)[0]['id'] == collided['in_skip']
    with pytest.raises(ValueError):
        StockPostingSkip.list_by_order('', X)
    with pytest.raises(ValueError):
        StockPostingSkip.mark_resolved_by_record(None, X, [1])


def test_list_unresolved_exposes_biz_type(collided):
    """全局待办用 LEFT JOIN 带出业务类型，批次缺失时也不隐身。"""
    from models.inventory import StockPostingSkip
    mine = [r for r in StockPostingSkip.list_unresolved()
            if r['id'] in (collided['out_skip'], collided['in_skip'])]
    assert len(mine) == 2
    assert {r['biz_type'] for r in mine} == {'outbound', 'inbound'}
