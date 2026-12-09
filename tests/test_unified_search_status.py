# -*- coding: utf-8 -*-
"""综合查询的过账状态标注测试（2026-11-24）。

验证 UnifiedSearch.search 的 posting_status 三态判定与 only_reversed 筛选：
- 判据复用库存账流水（uniq_key = 类型:record_id，:rev 后缀即冲销）
- 纯只读：不写库、不改任何业务字段
- 三类单据隔离、未过账对照、页面渲染含状态列

用 conftest 的 worklog_test.db（生产库副本），依赖其中真实存在的：
  #4707 (outbound:4707 + :rev) → reversed
  #4708 / #4709 (outbound:) → posted
"""
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import get_db
from models.orders import UnifiedSearch


@pytest.fixture
def logged_client(client):
    """自建 staff 并登录 —— 不要硬编码库里已有的固定 id。

    ⚠️ 2026-12-05:原测试硬编码 `operator_id=6220`。单独跑能过,全量跑必红:
    `test_auth.py` / `test_coding_pool.py` / `test_create_task_transaction.py` /
    `test_e2e_task_flow.py` 在 setUp 里会 `DELETE FROM staff`(整表清空,清的是
    全 session 共用的 worklog_test.db)。清完之后 6220 就不存在了,
    `app.py._require_login` 的「session 里的 staff 被删 → 跳 /login」分支触发,
    页面拿到的是 302 重定向页而不是 /unified-search 本体。
    现在改成自己建一个 active staff,用完删掉。
    """
    from models.tasks_flow import StaffDB
    op = StaffDB.create(name='统一查询测试员', role='文员', is_active=1)
    with client.session_transaction() as s:
        s['operator_id'] = op['id']
    yield client
    try:
        conn = get_db()
        conn.execute('DELETE FROM staff WHERE id = ?', (op['id'],))
        conn.commit()
        conn.close()
    except Exception:
        pass


def _rows(scope, **kw):
    return UnifiedSearch.search(scope=scope, **kw)


def _by_record(rows, record_id):
    for r in rows:
        if r['record_id'] == record_id:
            return r
    return None


def test_posting_status_three_states():
    """三类状态判定正确：冲销 / 已过账 / 未过账。"""
    rows = _rows(['shipping'], start_date='2026-11-24', end_date='2026-11-24')
    assert rows, '测试库应有 11-24 的出货明细'
    r4707 = _by_record(rows, 4707)
    assert r4707 and r4707['posting_status'] == 'reversed'
    assert r4707['reversed_at'], '已冲销应有 reversed_at'
    r4708 = _by_record(rows, 4708)
    r4709 = _by_record(rows, 4709)
    assert r4708 and r4708['posting_status'] == 'posted'
    assert r4709 and r4709['posting_status'] == 'posted'
    assert r4708['reversed_at'] is None


def test_unposted_detail_is_none():
    """没有过账流水的明细标记为 none（用更早日期的历史单做对照）。"""
    rows = _rows(['shipping'], start_date='2026-11-23', end_date='2026-11-23')
    if not rows:
        return  # 测试库该日无单则跳过此对照
    assert any(r['posting_status'] == 'none' for r in rows), \
        '历史未过账明细应标 none'


def test_only_reversed_filter():
    """only_reversed=True 只返回已冲销明细，且每条都带 reversed_at。"""
    all_rows = _rows(['shipping'], start_date='2026-11-24', end_date='2026-11-24')
    rev_rows = _rows(['shipping'], start_date='2026-11-24', end_date='2026-11-24',
                     only_reversed=True)
    assert rev_rows, '应有已冲销明细'
    assert all(r['posting_status'] == 'reversed' for r in rev_rows)
    assert all(r['reversed_at'] for r in rev_rows)
    assert len(rev_rows) < len(all_rows), '筛选后应比全部少'


def test_scope_isolation():
    """入库/装柜范围不会把出货的冲销状态串过来。"""
    rows = _rows(['inbound', 'loading'], start_date='2026-11-24', end_date='2026-11-24')
    assert all(r['type'] in ('inbound', 'loading') for r in rows)
    assert all(_by_record(rows, 4707) is None for _ in [0]), \
        '出货明细 4707 不应出现在入库/装柜范围'


def test_readonly_no_db_change():
    """查询是纯只读：不新增流水、不改库存行。"""
    conn = get_db()
    before_ledger = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
    before_stock = conn.execute('SELECT COUNT(*) FROM product_stock').fetchone()[0]
    conn.close()
    _rows(['shipping', 'inbound', 'loading'], start_date='2026-11-01', end_date='2026-11-24')
    conn = get_db()
    after_ledger = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
    after_stock = conn.execute('SELECT COUNT(*) FROM product_stock').fetchone()[0]
    conn.close()
    assert before_ledger == after_ledger, '查询不应写流水'
    assert before_stock == after_stock, '查询不应改库存行'


def test_api_only_reversed_param(logged_client):
    """API 透传 only_reversed 参数。"""
    body = {'scope': ['shipping'], 'start_date': '2026-11-24', 'end_date': '2026-11-24',
            'only_reversed': True}
    r = logged_client.post('/api/v1/unified-search', json=body)
    d = r.get_json()
    assert r.status_code == 200 and d['success']
    assert d['count'] >= 1
    assert all(x['posting_status'] == 'reversed' for x in d['results'])


def test_page_has_status_column(logged_client):
    """页面含状态列、已冲销复选框与三态样式定义。"""
    resp = logged_client.get('/unified-search')
    # 先断言状态码 —— 拿不到页面时(302 跳登录)下面的 token 断言会给出误导性信息
    assert resp.status_code == 200, f'/unified-search 应返回 200,实际 {resp.status_code}'
    html = resp.get_data(as_text=True)
    for token in ['id="only_reversed"', '<th>状态</th>', 'ps-reversed',
                  'ps-posted', 'ps-none', 'row-reversed', 'qty-void', 'statusMap']:
        assert token in html, '页面缺少: ' + token
