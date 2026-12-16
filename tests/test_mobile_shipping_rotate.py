# -*- coding: utf-8 -*-
"""移动端出货：上传端点接受 rotate_deg 并 Pillow 旋转。"""
import io
import os
import tempfile

import pytest
from PIL import Image

from app import create_app


@pytest.fixture
def client():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    import models._db as db_mod
    original = db_mod.DB_PATH
    db_mod.DB_PATH = path
    from models._init import init_db
    init_db()
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()
        from models.orders import ShippingOrder, ShippingRecord
        oid = ShippingOrder.create("2026-08-09", "客户")
        # 实际签名: (date, customer, product_name, specification, quantity, unit, remark, order_pk)
        rid = ShippingRecord.create(
            "2026-08-09", "客户", "杂胶海绵", "黑色 5mm", 100, "y", "",
            order_pk=oid,
        )
        yield c, oid, rid
    db_mod.DB_PATH = original
    try:
        os.unlink(path)
    except OSError:
        pass


def _make_png(width=64, height=64, color=(255, 0, 0)):
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def test_rotate_180_accepted(client, monkeypatch):
    c, oid, rid = client
    # mock 后台 OCR 处理线程，避免真实加载 PaddleOCR
    from blueprints import shipping as shipping_mod
    monkeypatch.setattr(
        shipping_mod.shipping_processor, "process_async", lambda *a, **k: None
    )
    png = _make_png()
    resp = c.post(
        f"/api/v1/shipping-orders/records/{rid}/images",
        data={
            "image": (io.BytesIO(png), "x.png"),
            "source": "upload",
            "rotate_deg": "180",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["success"] is True
    assert body["async"] is True
    img = body["images"][0]
    # 落盘后图尺寸与旋转后一致
    from models.orders import ShippingImage
    file_path = ShippingImage.get_by_id(img["image_id"])["file_path"]
    abs_path = os.path.join(os.getcwd(), file_path)
    with Image.open(abs_path) as im:
        assert im.size == (64, 64)  # 180° 旋转尺寸不变


def test_rotate_invalid_returns_400(client):
    c, oid, rid = client
    png = _make_png()
    resp = c.post(
        f"/api/v1/shipping-orders/records/{rid}/images",
        data={
            "image": (io.BytesIO(png), "x.png"),
            "source": "upload",
            "rotate_deg": "45",
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "方向参数非法" in resp.get_json()["error"]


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
