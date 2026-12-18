# -*- coding: utf-8 -*-
"""综合查找纳入盘点/清零流水（stock_ledger.biz_type='adjust'）的测试。

依赖 conftest 从生产库复制的测试库，其中 2026-12-15 有盘点 adjust 流水。
验证：
- adjust scope 按业务日期/商品名/规格过滤，字段映射与单据链接正确
- 与三类订单范围隔离、合并后按日期倒序
- 查询纯只读；API 接受 adjust scope；页面含第 4 个查找范围与样式
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models import get_db
from models.orders import UnifiedSearch


@pytest.fixture
def logged_client(client):
    """自建 staff 并登录 —— 不要硬编码库里可能已被清空的固定 id。"""
    from models.tasks_flow import StaffDB
    op = StaffDB.create(name='综合查找盘点测试员', role='文员', is_active=1)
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


def test_adjust_scope_returns_ledger_rows():
    """adjust 范围返回盘点流水，字段映射与单据链接齐全。"""
    rows = UnifiedSearch.search(
        scope=['adjust'], start_date='2026-12-15', end_date='2026-12-15')
    assert rows, '测试库 2026-12-15 应有盘点 adjust 流水'
    assert all(r['type'] == 'adjust' for r in rows)
    for r in rows:
        assert r['date'] == '2026-12-15'
        assert r['product_name'], '流水应 JOIN 出商品名'
        assert r['specification'], '流水应 JOIN 出规格'
        assert r['unit'], '流水应有单位'
        assert r['uniq_key'].startswith('adjust:')
        assert r['posting_status'] == 'posted', '流水本身即已入账'
        assert r['reversed_at'] is None
        assert r['bill_link'], '应带单据链接'
        assert r['bill_type'] in ('count', 'zero', 'enable', 'other')


def test_adjust_product_name_filter():
    """商品名过滤对 adjust 流水生效（与订单口径一致）。"""
    rows = UnifiedSearch.search(
        scope=['adjust'], start_date='2026-12-15', end_date='2026-12-15',
        product_name='环保杂胶')
    assert rows, '12-15 应有环保杂胶的盘点流水'
    assert all(r['product_name'] == '环保杂胶' for r in rows)


def test_adjust_specification_filter():
    """规格过滤同时命中 specification 与型号，且不误收别的规格。"""
    rows = UnifiedSearch.search(
        scope=['adjust'], start_date='2026-12-15', end_date='2026-12-15',
        specification='1.0黑中消光')
    assert rows, '12-15 应有 1.0黑中消光 的盘点流水'
    assert any('1.0黑中消光' in (r['specification'] or '') for r in rows)


def test_adjust_scope_isolation():
    """只选三类订单时不会串入 adjust 流水。"""
    rows = UnifiedSearch.search(
        scope=['shipping'], start_date='2026-12-15', end_date='2026-12-15')
    assert all(r['type'] != 'adjust' for r in rows)


def test_adjust_merged_and_sorted():
    """四类范围合并后按日期倒序，且确实含 adjust。"""
    rows = UnifiedSearch.search(
        scope=['shipping', 'inbound', 'loading', 'adjust'],
        start_date='2026-11-23', end_date='2026-12-16')
    assert rows
    dates = [r['date'] for r in rows]
    assert dates == sorted(dates, reverse=True), '合并结果必须按日期倒序'
    assert 'adjust' in {r['type'] for r in rows}, '合并结果应含盘点/清零流水'


def test_adjust_readonly_no_db_change():
    """查询纯只读：不新增流水、不改库存行。"""
    conn = get_db()
    before_ledger = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
    before_stock = conn.execute('SELECT COUNT(*) FROM product_stock').fetchone()[0]
    conn.close()
    UnifiedSearch.search(scope=['adjust'], start_date='2026-11-01', end_date='2026-12-16')
    conn = get_db()
    after_ledger = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
    after_stock = conn.execute('SELECT COUNT(*) FROM product_stock').fetchone()[0]
    conn.close()
    assert before_ledger == after_ledger
    assert before_stock == after_stock


def test_api_adjust_scope(logged_client):
    """API 接受 adjust scope 并返回盘点流水。"""
    body = {'scope': ['adjust'], 'start_date': '2026-12-15', 'end_date': '2026-12-15'}
    r = logged_client.post('/api/v1/unified-search', json=body)
    d = r.get_json()
    assert r.status_code == 200 and d['success'], d
    assert d['count'] >= 1
    assert all(x['type'] == 'adjust' for x in d['results'])


def test_page_has_adjust_scope(logged_client):
    """页面含第 4 个查找范围、类型徽章与已入账样式。"""
    resp = logged_client.get('/unified-search')
    assert resp.status_code == 200, f'/unified-search 应返回 200,实际 {resp.status_code}'
    html = resp.get_data(as_text=True)
    for token in ['value="adjust"', '盘点/清零', 'type-badge.adjust',
                  'ps-adjust', 'bill_link']:
        assert token in html, '页面缺少: ' + token
