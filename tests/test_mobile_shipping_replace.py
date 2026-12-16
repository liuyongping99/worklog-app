# -*- coding: utf-8 -*-
import os
import tempfile

import pytest

from app import create_app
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
        yield c, oid, rid
    db_mod.DB_PATH = original
    os.unlink(path)


def test_replace_old_after_new_green(client):
    c, oid, rid = client
    iid_old = ShippingImage.create(oid, "upload\\2026-08\\a.jpg", "a.jpg", "upload", rid, 1)
    iid_new = ShippingImage.create(oid, "upload\\2026-08\\b.jpg", "b.jpg", "upload", rid, 2)
    ShippingImage.set_match(iid_old, "yellow", 0.6, "模糊", "local_fuzzy")
    ShippingImage.set_match(iid_new, "green", 0.95, "一致", "local_fuzzy")
    resp = c.delete(f"/api/v1/shipping-orders/images/{iid_old}")
    assert resp.status_code == 200
    assert ShippingImage.get_by_id(iid_old) is None
    assert ShippingImage.get_by_id(iid_new) is not None


def test_replace_keep_old_if_new_not_green(client):
    c, oid, rid = client
    iid_old = ShippingImage.create(oid, "upload\\2026-08\\a.jpg", "a.jpg", "upload", rid, 1)
    iid_new = ShippingImage.create(oid, "upload\\2026-08\\b.jpg", "b.jpg", "upload", rid, 2)
    ShippingImage.set_match(iid_old, "green", 0.95, "一致", "local_fuzzy")
    ShippingImage.set_match(iid_new, "yellow", 0.6, "模糊", "local_fuzzy")
    assert ShippingImage.get_by_id(iid_old) is not None
    assert ShippingImage.get_by_id(iid_new) is not None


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
