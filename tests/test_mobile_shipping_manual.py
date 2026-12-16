# -*- coding: utf-8 -*-
"""移动端出货：人工确认幂等 + 详情路由注入 set_log_context（Task 9）。"""
import os
import tempfile

import pytest

from app import create_app
from models._db import DB_PATH
from models._init import init_db
from models.orders import ShippingOrder, ShippingRecord, ShippingImage


@pytest.fixture
def client():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    import models._db as db_mod
    original = db_mod.DB_PATH
    db_mod.DB_PATH = path
    init_db()
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()
        oid = ShippingOrder.create("2026-08-09", "客户")
        rid = ShippingRecord.create(oid, "商品", "规格", 1, "件", "")
        iid = ShippingImage.create(oid, "upload\\2026-08\\a.jpg", "a.jpg", "upload", rid, 1)
        ShippingImage.set_match(iid, "yellow", 0.6, "OCR差异", "local_fuzzy")
        yield c, oid, rid, iid
    db_mod.DB_PATH = original
    # ⚠️ 临时库可能还被应用侧的 sqlite 连接占着(Windows)→ 删不掉就跳过
    try:
        os.unlink(path)
    except OSError:
        pass


def test_manual_verify_marks_human(client):
    c, oid, rid, iid = client
    resp = c.post(
        f"/api/v1/shipping-orders/images/{iid}/manual-verify",
        json={"verified": True},
    )
    assert resp.status_code == 200
    img = ShippingImage.get_by_id(iid)
    assert img["human_verified"] == 1


def test_manual_verify_idempotent(client):
    c, oid, rid, iid = client
    for _ in range(2):
        resp = c.post(
            f"/api/v1/shipping-orders/images/{iid}/manual-verify",
            json={"verified": True},
        )
        assert resp.status_code == 200
    img = ShippingImage.get_by_id(iid)
    assert img["human_verified"] == 1


def test_log_context_set_in_mobile_route(client, monkeypatch):
    """访问详情路由不应报错，且应在路由体内调用过 set_log_context
    （具体 biz/order_id 值由实现决定，宽松断言）。"""
    from blueprints import mobile_shipping as mship

    captured = []

    def fake_set(**kw):
        captured.append(kw)

    # 拦截 mobile_shipping 视图内导入的 set_log_context
    monkeypatch.setattr(mship, "set_log_context", fake_set)

    c, oid, rid, iid = client
    resp = c.get(f"/m/shipping-today/order/{oid}")
    assert resp.status_code == 200
    # 至少有一次调用携带了 order_id
    assert any("order_id" in kw for kw in captured), f"未捕获到 set_log_context 调用: {captured}"
    # 至少 biz 标签被注入
    assert any(kw.get("biz") == "mobile_shipping" for kw in captured), f"未注入 biz='mobile_shipping': {captured}"


# ── 2026-12-16 A 档-1:闸门加了 is_active 复检 → operator_id 必须是真实在册的人 ──
def _test_operator_id(role='文员'):
    """造一个真实在册且启用的操作员(每次调都新建,避免跨临时库缓存串号)。

    ⚠️ 这里自己写 SQL 而不是用 StaffDB.create():后者**不关连接** →
    Windows 上临时库文件仍被占着 → tearDown 的 os.unlink 报 WinError 32
    (测试红了,但跟业务无关)。自己写就必须自己 close()。
    """
    from models._db import get_db
    conn = get_db()
    try:
        # 临时库可能没建过 staff 表(没跑 init_db 的用例)→ 兜一个最小表
        conn.execute(
            'CREATE TABLE IF NOT EXISTS staff ('
            'id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, '
            'role TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, '
            "created_at TEXT DEFAULT (datetime('now','localtime')))")
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES (?, ?, 1, datetime('now','localtime'))",
            ('闸门测试员', role))
        conn.commit()
        sid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
    finally:
        conn.close()
    return int(sid)
