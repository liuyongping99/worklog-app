# -*- coding: utf-8 -*-
"""移动端出货：OCR 平均置信度 < 0.5 时 reason 追加"模糊"提示（Task 6）。"""
import io
import os
import tempfile
import time

import pytest
from PIL import Image

from app import create_app
from tests.tempdb_helpers import anchor_temp_db, drain_new_jobs, known_async_jobs, release_temp_db


@pytest.fixture
def client():
    known_jobs = known_async_jobs()  # (id, started) 对，避免跨库 id 重号误判
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    import models._db as db_mod
    original = db_mod.DB_PATH
    db_mod.DB_PATH = path
    from models._init import init_db
    init_db()
    # WAL 锚连接：临时库 init 后若所有连接都关闭，SQLite 会 checkpoint 并删除
    # -wal/-shm；此时后台 OCR 线程与新请求连接各自切 journal_mode，会撞上瞬态
    # readonly database（实测 probe_write FAIL 而后一条连接 OK）。保持一条连接
    # 到 teardown，让 WAL 文件常驻，消除竞态。
    anchor = anchor_temp_db()
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        with c.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()
        from models.orders import ShippingOrder, ShippingRecord
        oid = ShippingOrder.create("2026-08-09", "客户")
        rid = ShippingRecord.create(
            "2026-08-09", "客户", "杂胶海绵", "黑色 5mm", 100, "y", "",
            order_pk=oid,
        )
        yield c, oid, rid
    # 行级图后台线程必须收尾：它持有 DB_PATH 引用，活过 teardown 会在路径
    # 还原后写错库，并在 Windows 上锁住临时 db 导致 unlink 失败。
    release_temp_db(anchor, db_mod, original, path, known_jobs)


def _make_png(width=64, height=64, color=(255, 255, 255)):
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _wait_async_done(shipping_mod, image_id, timeout=3.0):
    """行级图走后台线程 OCR+AI；测试要等它跑完才能读 DB。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = shipping_mod._ASYNC_JOBS.get(image_id) or {}
        if info.get("state") in ("done", "error"):
            return info
        time.sleep(0.02)
    raise AssertionError(f"async job for image_id={image_id} 没在 {timeout}s 内完成")


def test_blur_reason_appended(monkeypatch, client):
    """avg_conf=0.4 时,reason 应追加 '[图像可能模糊，建议重拍]'。"""
    c, oid, rid = client
    from blueprints import shipping as shipping_mod
    from models.orders import ShippingImage

    def fake_process(image_id, filepath, record, order_id, record_id):
        # 模拟 OCR 完成后写库：先写入基础 match,再追加模糊提示
        ShippingImage.set_match(image_id, "yellow", 0.4, "标签疑似", "local_fuzzy")
        from blueprints.ocr_pipeline import _append_blur_reason_if_low_conf
        _append_blur_reason_if_low_conf(ShippingImage, image_id, avg_conf=0.4)
        shipping_mod._ASYNC_JOBS[image_id] = {"state": "done", "finished": time.time()}

    monkeypatch.setattr(shipping_mod.shipping_processor, "process_async", fake_process)

    png = _make_png()
    resp = c.post(
        f"/api/v1/shipping-orders/records/{rid}/images",
        data={"image": (io.BytesIO(png), "x.png"), "source": "upload"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    iid = resp.get_json()["images"][0]["image_id"]
    _wait_async_done(shipping_mod, iid)

    img = ShippingImage.get_by_id(iid)
    assert "模糊" in img["reason"], f"reason 中找不到'模糊': {img['reason']!r}"
    assert "图像可能模糊" in img["reason"]


def test_sharp_no_blur_reason(monkeypatch, client):
    """avg_conf=0.9 时,reason 不应追加模糊提示。"""
    c, oid, rid = client
    from blueprints import shipping as shipping_mod
    from models.orders import ShippingImage

    def fake_process(image_id, filepath, record, order_id, record_id):
        ShippingImage.set_match(image_id, "green", 0.95, "一致", "local_fuzzy")
        from blueprints.ocr_pipeline import _append_blur_reason_if_low_conf
        _append_blur_reason_if_low_conf(ShippingImage, image_id, avg_conf=0.9)
        shipping_mod._ASYNC_JOBS[image_id] = {"state": "done", "finished": time.time()}

    monkeypatch.setattr(shipping_mod.shipping_processor, "process_async", fake_process)

    png = _make_png()
    resp = c.post(
        f"/api/v1/shipping-orders/records/{rid}/images",
        data={"image": (io.BytesIO(png), "x.png"), "source": "upload"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    iid = resp.get_json()["images"][0]["image_id"]
    _wait_async_done(shipping_mod, iid)

    img = ShippingImage.get_by_id(iid)
    assert "模糊" not in img["reason"], f"清晰图不应有模糊提示: {img['reason']!r}"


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
