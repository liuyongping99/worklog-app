# -*- coding: utf-8 -*-
"""全量库存流水页 /stock-ledger 的测试。

口径:只读页,和 /api/v1/stock/ledger 共用 StockLedger.list_ledger/count_ledger,
日期筛 occurred_at(业务日期),红冲行保留并标「红冲」。
"""
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _conn():
    from models import get_db
    return get_db()


def _one_ledger():
    conn = _conn()
    try:
        # 与 list_ledger() 同口径：页面按 occurred_at DESC, id DESC 排序且默认
        # 只显示第一页 50 条。若取「id 最大」而业务日期较旧，会被分页截掉 → 假失败。
        return conn.execute(
            'SELECT l.*, p.product_name FROM stock_ledger l '
            'LEFT JOIN product p ON p.product_id = l.product_id '
            'ORDER BY l.occurred_at DESC, l.id DESC LIMIT 1').fetchone()
    finally:
        conn.close()


@pytest.fixture
def operator(client):
    """API 校验需要 session;页面本身只读,但顺带挂上以测 API 一致性。"""
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES ('流水页测试员', '文员', 1, datetime('now','localtime'))")
        conn.commit()
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
        sess['operator_name'] = '流水页测试员'
    return sid


def test_page_renders_filters_and_table(client, operator):
    html = client.get('/stock-ledger').get_data(as_text=True)
    assert '库存流水' in html
    for label in ('仓库', '商品 ID', '业务类型', '开始日期', '结束日期'):
        assert label in html, label
    for th in ('业务日期', '商品', '类型', '数量', '余额', '备注'):
        assert th in html, th
    assert 'href="/stock-ledger"' in html  # 导航/重置入口


def test_page_shows_real_ledger_row(client, operator):
    row = _one_ledger()
    assert row is not None, '测试库至少要有一条流水'
    html = client.get('/stock-ledger?warehouse_id=%d&page_size=50' % row['warehouse_id']).get_data(as_text=True)
    assert '共 ' in html
    assert (row['product_name'] or ('SKU #' + str(row['product_id']))) in html
    assert (row['occurred_at'] or '')[:10] in html


def test_product_filter_matches_api_total(client, operator):
    row = _one_ledger()
    qs = 'warehouse_id=%d&product_id=%d' % (row['warehouse_id'], row['product_id'])
    html = client.get('/stock-ledger?' + qs).get_data(as_text=True)
    api = client.get('/api/v1/stock/ledger?' + qs).get_json()
    assert api['success'] is True
    m = re.search(r'共\s*<b>(\d+)</b>\s*条流水', html)
    assert m, '页面没有总数统计'
    assert int(m.group(1)) == api['total']


def test_invalid_date_shows_error(client, operator):
    r = client.get('/stock-ledger?date_from=not-a-date')
    assert r.status_code == 200
    assert 'date_from 格式错误' in r.get_data(as_text=True)


def test_pagination_links_present(client, operator):
    r = client.get('/stock-ledger?page_size=1')
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    if '共 <b>1</b> 条流水' not in html:
        assert '下一页' in html
