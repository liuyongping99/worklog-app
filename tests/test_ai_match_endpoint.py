"""整单 AI 匹配端点 集成测试（monkeypatch OCR 提字 + DeepSeek 比对）。"""
import os
import sys
import unittest
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import fake_png_bytes as _PNG  # noqa: E402,F401

import models._db as _db


class AiMatchEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, ShippingOrder, ShippingRecord, ShippingImage
        init_db()
        # ShippingOrder.create(date, customer) — positional
        self.oid = ShippingOrder.create('2026-07-23', 'T')
        # ShippingRecord.create(date, customer, product, spec, qty, unit, remark, order_pk)
        self.rid = ShippingRecord.create(
            '2026-07-23', 'T', '硬加面', '黑色', '10', 'y', '', self.oid,
        )
        # 端点会把 img['relative_path'] 拼到 BASE_DIR/upload/ 下,所以需要真实文件
        # relative_path = file_path 去掉 'upload/' 前缀 → '2026-07/a.png'
        # 端点拼出: BASE_DIR/upload/2026-07/a.png
        from blueprints._helpers import BASE_DIR
        self._upload_dir = os.path.join(BASE_DIR, 'upload', '2026-07')
        os.makedirs(self._upload_dir, exist_ok=True)
        self._img_abspath = os.path.join(self._upload_dir, 'a.png')
        with open(self._img_abspath, 'wb') as f:
            f.write(_PNG())
        ShippingImage.create(order_pk=self.oid, file_path='upload/2026-07/a.png', record_pk=self.rid)
        from app import create_app
        self.client = create_app().test_client()
        with self.client.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()

    def tearDown(self):
        _db.DB_PATH = self._orig
        # ⚠️ 临时库可能还被应用侧的 sqlite 连接占着(Windows)→ 删不掉就跳过
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass
        try:
            os.unlink(self._img_abspath)
        except OSError:
            pass

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_ai_match_updates_rows(self, mock_get_engine):
        """端点应跑 PaddleOCR + DeepSeek,把 verdict 写到 shipping_images.match_status。

        NP0-1 之后 paddleocr 走 get_ocr_engine 单例,需要按引擎名分发 fake 实例。
        """
        fake_paddle = mock.MagicMock()
        fake_paddle.extract_text.return_value = '硬加面 黑色'
        fake_ds = mock.MagicMock()
        fake_ds.compare_rows.return_value = [
            {'record_id': self.rid, 'match_status': 'green', 'reason': '品名规格一致'}
        ]
        mock_get_engine.side_effect = lambda name: fake_paddle if name == 'paddleocr' else fake_ds

        resp = self.client.post(f'/api/v1/shipping-orders/{self.oid}/ai-match')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body['success'])
        self.assertEqual(body['results'][0]['match_status'], 'green')
        self.assertIn('summary', body)

        from models import ShippingImage
        imgs = ShippingImage.get_by_record(self.rid)
        self.assertEqual(imgs[0]['match_status'], 'green')

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_ai_match_normalizes_off_spec_status(self, mock_get_engine):
        """LLM 返回 'GREEN'/'Yellow'/'OK'/'foo' 等不规范值时,端点必须归一为小写并计入 summary。"""
        fake_paddle = mock.MagicMock()
        fake_paddle.extract_text.return_value = '硬加面 黑色'
        fake_ds = mock.MagicMock()
        fake_ds.compare_rows.return_value = [
            {'record_id': self.rid, 'match_status': 'GREEN', 'reason': ''},
            {'record_id': self.rid, 'match_status': 'Yellow', 'reason': ''},
            {'record_id': self.rid, 'match_status': 'OK', 'reason': ''},
            {'record_id': self.rid, 'match_status': 'foo', 'reason': ''},
        ]
        mock_get_engine.side_effect = lambda name: fake_paddle if name == 'paddleocr' else fake_ds

        resp = self.client.post(f'/api/v1/shipping-orders/{self.oid}/ai-match')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        statuses = [r['match_status'] for r in body['results']]
        self.assertEqual(statuses, ['green', 'yellow', 'green', 'red'])
        # OK→green, foo→red, GREEN→green, Yellow→yellow: 2 ✓ / 1 ⚠ / 1 ✗
        self.assertIn('4 行已核对', body['summary'])
        self.assertIn('2 ✓', body['summary'])
        self.assertIn('1 ⚠', body['summary'])
        self.assertIn('1 ✗', body['summary'])

        from models import ShippingImage
        imgs = ShippingImage.get_by_record(self.rid)
        # 所有 set_match 调用都用规范化值,最后一条是 'red'
        self.assertIn(imgs[0]['match_status'], {'green', 'yellow', 'red'})


    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_ai_match_all_exempt_returns_skipped_200(self, mock_get_engine):
        """整单明细都是标签图品类(拷贝纸)时早退 200/skipped,不得报 400 或跑 OCR。"""
        import sqlite3
        conn = sqlite3.connect(self.tmp.name)
        conn.execute('UPDATE shipping_records SET product_name=? WHERE id=?',
                     ('拷贝纸', self.rid))
        conn.commit()
        conn.close()

        resp = self.client.post(f'/api/v1/shipping-orders/{self.oid}/ai-match')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body['success'])
        self.assertTrue(body['skipped'])
        self.assertEqual(body['results'], [])
        self.assertIn('已跳过 AI 比对', body['summary'])
        # 早退闸门在 OCR 之前:一个引擎都不能取,更不该建 PaddleOCR 实例
        mock_get_engine.assert_not_called()

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_ai_match_empty_order_returns_skipped_200(self, mock_get_engine):
        """空订单也早退,文案不能误报成「标签图品类」。"""
        import sqlite3
        conn = sqlite3.connect(self.tmp.name)
        conn.execute('DELETE FROM shipping_records WHERE id=?', (self.rid,))
        conn.commit()
        conn.close()

        resp = self.client.post(f'/api/v1/shipping-orders/{self.oid}/ai-match')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_json()
        self.assertTrue(body['success'])
        self.assertTrue(body['skipped'])
        self.assertIn('暂无明细', body['summary'])
        mock_get_engine.assert_not_called()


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
