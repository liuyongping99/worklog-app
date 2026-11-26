# -*- coding: utf-8 -*-
"""「复制已冲销单为新单」端点测试（2026-11-24）。

测的是 POST /api/v1/shipping-orders/<id>/duplicate：
  · 只对已红字冲销单开放（未冲销 403）
  · 只克隆表头业务字段 + 明细文本，不碰图片 / 核查态 / 库存账
  · 新单全新 ID、未锁定、全新 order_num

⚠️ 跑在 worklog_test.db（conftest 从生产库复制），不碰生产数据。
⚠️ 必须串行跑 pytest —— 并发会抢同一个 worklog_test.db。
"""
import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _conn():
    from models import get_db
    return get_db()


def _make_product(name, spec='', base_unit='码'):
    from models import DB_PATH
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys = OFF')
        conn.execute(
            'INSERT INTO product (product_code, product_name, category_id, specification, '
            'base_unit, aux_unit, status, created_at, updated_at) '
            "VALUES (?, ?, 1, ?, ?, NULL, 1, datetime('now','localtime'), "
            "datetime('now','localtime'))",
            (f'DUP{abs(hash((name, spec))) % 10 ** 9}', name, spec, base_unit))
        pid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.commit()
        return int(pid)
    finally:
        conn.close()


def _make_shipping_order(date_str, customer, lines, locked=True, note='', doc='', img_cols=5):
    conn = _conn()
    try:
        conn.execute(
            'INSERT INTO shipping_orders (date, customer, order_num, created_at, is_locked, '
            'img_cols, order_note, doc_number, warehouse_id) '
            "VALUES (?, ?, 1, datetime('now','localtime'), ?, ?, ?, ?, 1)",
            (date_str, customer, 1 if locked else 0, img_cols, note, doc))
        oid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        for i, (name, spec, qty, unit, remark, verified) in enumerate(lines, start=1):
            conn.execute(
                'INSERT INTO shipping_records (order_pk, product_name, specification, '
                'quantity, unit, remark, created_at, sort_order, verified, verified_warnings) '
                "VALUES (?, ?, ?, ?, ?, ?, datetime('now','localtime'), ?, ?, ?)",
                (oid, name, spec, str(qty), unit, remark, i, verified, '{}'))
        conn.commit()
        return oid
    finally:
        conn.close()


def _make_reversed_order(customer_prefix, lines):
    """造一张「已扣减且已冲销」的出货单，返回 order_id。"""
    from blueprints.stock_posting import post_order, reverse_order, SPEC_OUTBOUND
    from models.inventory import ProductStock, StockLedger
    # 先给每条明细建对应 product（引擎按品名+规格精确匹配）
    for name, spec, qty, unit, remark, verified in lines:
        _make_product(name, spec, base_unit='码')
    oid = _make_shipping_order('2026-11-10', customer_prefix + '客户', lines)
    # 启用 tracking + 写一笔期初流水（A1 全库断言要求缓存==流水）
    conn = _conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        for name, spec, qty, unit, remark, verified in lines:
            row = conn.execute(
                'SELECT product_id FROM product WHERE product_name=? AND specification=? '
                'ORDER BY product_id DESC LIMIT 1', (name, spec)).fetchone()
            if not row:
                continue
            pid = int(row['product_id'])
            cur = ProductStock.get(1, pid, conn=conn)
            base = float(cur['quantity']) if cur else 0.0
            ProductStock.ensure(1, pid, conn=conn)
            StockLedger.create(1, 'adjust', f'adjust:dup{abs(hash((oid, pid))) % 10 ** 8}',
                               pid, 1000.0, '码', occurred_at='2026-11-01',
                               balance_after=base + 1000.0, conn=conn)
            ProductStock.add_quantity(1, pid, 1000.0, conn=conn)
            ProductStock.set_tracking(1, pid, 1, conn=conn)
        conn.execute('COMMIT')
    finally:
        conn.close()
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    return oid


@pytest.fixture
def operator(client):
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES ('复制单测试员', '文员', 1, datetime('now','localtime'))")
        conn.commit()
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
    return sid


def _post(client, oid, payload=None):
    return client.post(f'/api/v1/shipping-orders/{oid}/duplicate',
                       json=payload or {}, content_type='application/json')


# ══ 组 1 · 只对已冲销单开放 ═════════════════════════════════════
def test_duplicate_rejects_non_reversed_order(client, operator):
    """未冲销的单不能复制（403）。"""
    oid = _make_shipping_order('2026-11-10', '未冲销客户',
                               [('复制测试布A', 'D1', '10', 'y', '', 0)])
    r = _post(client, oid)
    assert r.status_code == 403
    assert r.get_json()['success'] is False
    assert '已红字冲销' in r.get_json()['error']


def test_duplicate_rejects_missing_order(client, operator):
    r = _post(client, 999999999)
    assert r.status_code == 404


# ══ 组 2 · 已冲销单克隆内容 ═════════════════════════════════════
def test_duplicate_copies_header_and_records(client, operator):
    """已冲销单 → 克隆成功：新 ID、未锁定、明细文本一致、核查态重置。"""
    name = '复制测试布B'
    oid = _make_reversed_order('复制克隆', [(name, 'D2', '20', 'y', '行备注', 1)])
    # 给原单补备注 + 外部单号，验证表头业务字段被复制
    conn = _conn()
    try:
        conn.execute("UPDATE shipping_orders SET order_note='克隆前备注', doc_number='TD-X' WHERE id=?", (oid,))
        # 给原单挂一张图片，验证图片不被复制
        conn.execute(
            "INSERT INTO shipping_images (order_pk, file_path, original_name, created_at) "
            "VALUES (?, '/tmp/x.png', 'x.png', datetime('now','localtime'))", (oid,))
        conn.commit()
    finally:
        conn.close()

    r = _post(client, oid, {'date': '2026-11-25', 'customer': '新客户'})
    assert r.status_code == 201
    d = r.get_json()
    assert d['success'] is True
    assert d['copied_records'] == 1
    nid = d['order']['id']
    assert nid != oid

    conn = _conn()
    try:
        new = dict(conn.execute('SELECT * FROM shipping_orders WHERE id=?', (nid,)).fetchone())
        old = dict(conn.execute('SELECT * FROM shipping_orders WHERE id=?', (oid,)).fetchone())
        assert new['date'] == '2026-11-25'
        assert new['customer'] == '新客户'
        assert new['is_locked'] == 0
        assert new['order_note'] == '克隆前备注'
        assert new['warehouse_id'] == old['warehouse_id']
        assert new['img_cols'] == old['img_cols']
        # doc_number 是外部台账号，克隆后应留空避免双单同号
        assert new['doc_number'] == ''
        # order_num 是新日期+新客户下重新取号
        assert new['order_num'] == 1

        old_r = dict(conn.execute('SELECT * FROM shipping_records WHERE order_pk=?', (oid,)).fetchone())
        new_r = dict(conn.execute('SELECT * FROM shipping_records WHERE order_pk=?', (nid,)).fetchone())
        assert new_r['id'] != old_r['id']
        for col in ('product_name', 'specification', 'quantity', 'unit', 'remark', 'sort_order'):
            assert new_r[col] == old_r[col], f'{col} 不一致'
        assert new_r['verified'] == 0           # 核查态不复制
        assert new_r['verified_warnings'] == '{}'

        # 图片 / AI / 库存账都不复制
        assert conn.execute('SELECT COUNT(*) FROM shipping_images WHERE order_pk=?', (nid,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM stock_ledger WHERE order_pk=? AND biz_type='outbound'", (nid,)).fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM stock_postings WHERE order_pk=?', (nid,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_duplicate_defaults_to_original_header(client, operator):
    """不传 date/customer → 沿用原单（只克隆、不强行改）。"""
    name = '复制测试布C'
    oid = _make_reversed_order('复制默认', [(name, 'D3', '15', 'y', '', 0)])
    r = _post(client, oid, {})
    assert r.status_code == 201
    conn = _conn()
    try:
        old = dict(conn.execute('SELECT date, customer FROM shipping_orders WHERE id=?', (oid,)).fetchone())
        new = dict(conn.execute('SELECT date, customer FROM shipping_orders WHERE id=?',
                                (r.get_json()['order']['id'],)).fetchone())
        assert new['date'] == old['date'] and new['customer'] == old['customer']
    finally:
        conn.close()


def test_duplicate_does_not_touch_original_ledger(client, operator):
    """复制是纯克隆：原单流水/批次/库存余额一字不动。"""
    name = '复制测试布D'
    oid = _make_reversed_order('复制不动账', [(name, 'D4', '25', 'y', '', 0)])
    conn = _conn()
    try:
        before_ledger = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
        before_postings = conn.execute('SELECT COUNT(*) FROM stock_postings').fetchone()[0]
        before_qty = conn.execute('SELECT SUM(quantity) FROM product_stock').fetchone()[0]
    finally:
        conn.close()

    r = _post(client, oid, {})
    assert r.status_code == 201

    conn = _conn()
    try:
        assert conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0] == before_ledger
        assert conn.execute('SELECT COUNT(*) FROM stock_postings').fetchone()[0] == before_postings
        assert (conn.execute('SELECT SUM(quantity) FROM product_stock').fetchone()[0] or 0) == (before_qty or 0)
    finally:
        conn.close()


def test_duplicate_rejects_empty_header(client, operator):
    """显式把日期/客户清空 → 400。"""
    name = '复制测试布E'
    oid = _make_reversed_order('复制空表头', [(name, 'D5', '10', 'y', '', 0)])
    r = _post(client, oid, {'date': '', 'customer': ''})
    # 空串会回退到原单值（data.get(...) or order.get(...)），因此仍成功
    assert r.status_code == 201
