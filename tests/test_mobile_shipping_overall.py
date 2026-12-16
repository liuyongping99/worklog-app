# -*- coding: utf-8 -*-
import io
import os
import tempfile

import pytest
from PIL import Image

from app import create_app
from models._init import init_db
from models.orders import ShippingOrder, ShippingImage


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
        yield c, oid
    db_mod.DB_PATH = original
    try:
        os.unlink(path)
    except OSError:
        pass


def _png():
    img = Image.new("RGB", (64, 64), (200, 200, 200))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def test_overall_image_no_ocr(monkeypatch, client):
    c, oid = client
    from blueprints import shipping as shipping_mod
    called = {"flag": False}

    def fake_process(*a, **k):
        called["flag"] = True

    monkeypatch.setattr(shipping_mod.shipping_processor, "process_async", fake_process)
    resp = c.post(
        f"/api/v1/shipping-orders/{oid}/images",
        data={"image": (io.BytesIO(_png()), "整体照.png"), "source": "upload", "original_name": "整体照-1.jpg"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201
    iid = resp.get_json()["image_id"]
    img = ShippingImage.get_by_id(iid)
    assert img["record_pk"] is None
    assert img["match_status"] is None
    assert called["flag"] is False


def test_overall_thumb_label_distinguishes_sources(client):
    c, oid = client
    resp = c.post(
        f"/api/v1/shipping-orders/{oid}/images",
        data={"image": (io.BytesIO(_png()), "堆放.png"), "source": "upload", "original_name": "堆放-2.jpg"},
        content_type="multipart/form-data",
    )
    iid = resp.get_json()["image_id"]
    img = ShippingImage.get_by_id(iid)
    assert "堆放" in img["original_name"]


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
