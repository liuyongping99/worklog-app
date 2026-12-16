"""行级图片上传后自动匹配打分 集成测试（monkeypatch OCR）。"""
import gc
import os
import sys
import io
import time
import unittest
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import fake_png_stream as _fake_png  # noqa: E402,F401

import models._db as _db


class RecordUploadMatchTests(unittest.TestCase):
    def setUp(self):
        from tests.tempdb_helpers import known_async_jobs
        self._known_jobs = known_async_jobs()
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, ShippingOrder, ShippingRecord
        init_db()
        # WAL 锚连接：临时库所有连接关闭会触发 checkpoint 删除 -wal/-shm，
        # 后台 OCR 线程与主请求并发切 journal_mode 时出现瞬态 readonly（500）。
        from tests.tempdb_helpers import anchor_temp_db
        self.anchor = anchor_temp_db()
        self.oid = ShippingOrder.create('2026-07-23', 'T')
        self.rid = ShippingRecord.create(
            '2026-07-23', 'T', '硬加面', '黑色', '10', 'y', '', self.oid,
        )
        from app import create_app
        self.app = create_app()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()

    def tearDown(self):
        from tests.tempdb_helpers import release_temp_db
        release_temp_db(self.anchor, _db, self._orig, self.tmp.name, self._known_jobs)

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_upload_returns_green_for_matching_label(self, mock_factory):
        """行级上传 → PaddleOCR（走单例工厂） → DeepSeek 判定一致 → 绿牌。

        NP0-1 之后生产代码改走 get_ocr_engine('paddleocr') 单例,原先 mock
        PaddleOCREngine 类的写法已不再拦截（无 PaddleOCREngine() 直接调用）。
        改成 mock 工厂函数返回 fake 引擎,行为一致。

        2026-07-31 改造:OCR+AI 比对改成后台线程异步跑,等待 _ASYNC_JOBS[iid]['state'] 完成。

        2026-12-15 正确性收口(第 2 批):**绿牌必须有核对者** ——
        DeepSeek 挂掉/返回非法结果时,本地 RapidFuzz 只是兜底,最高只到黄牌
        (见 tests/test_upload_ai_routing.py 里降级路径的断言)。
        所以本用例改成 mock DeepSeek 返回合法 green 裁决,绿牌由它出。
        """
        mock_factory.return_value.extract_text.return_value = '硬加面 黑色 1.5m'
        # 2026-08-10 Task 6:同步 mock extract_text_with_conf,避免 MagicMock 不可解包
        mock_factory.return_value.extract_text_with_conf.return_value = ('硬加面 黑色 1.5m', 0.95)
        # DeepSeek 侧的合法裁决(同一个 mock 同时充当 paddleocr 与 deepseek)
        mock_factory.return_value.compare_single_record.return_value = {
            'match_status': 'green',
            'match_score': 95.0,
            'reason': '品名规格一致',
            'prompt_text': 'PROMPT',
            'raw_response': '{"ok": true}',
        }
        data = {'image': (_fake_png(), 'label.png')}
        resp = self.client.post(
            f'/api/v1/shipping-orders/records/{self.rid}/images',
            data=data, content_type='multipart/form-data'
        )
        self.assertEqual(resp.status_code, 201)
        img = resp.get_json()['images'][0]
        self.assertTrue(img.get('processing'),
            f'上传端点应立即返回 processing=True(后台异步),实际 {img}')
        # 等待后台线程完成
        from blueprints.shipping import _ASYNC_JOBS
        import time
        iid = img['image_id']
        deadline = time.time() + 5
        while time.time() < deadline and _ASYNC_JOBS.get(iid, {}).get('state') == 'processing':
            time.sleep(0.05)
        # 重新查 DB(后台线程 set_match 已写)
        from models import ShippingImage
        rec = ShippingImage.get_by_id(iid)
        self.assertEqual(rec['match_status'], 'green',
            f'异步处理后应为 green,实际 {rec}')
        # 异步后 score 也只在 DB 里(上传响应的 match_score 恒为 None)
        self.assertGreaterEqual(rec['match_score'], 85)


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

if __name__ == '__main__':
    unittest.main()
