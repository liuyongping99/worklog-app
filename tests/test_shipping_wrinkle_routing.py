"""行级图接口接「退化类型门控」集成测试。

2026-12-05 更新:生产路由已从 CLAHE 开关 `apply_wrinkle_enhance=True` 改为退化类型参数
`preprocess_kind='form_nolines'`(见 blueprints/ocr_pipeline.py:183-185)。
`apply_wrinkle_enhance` 只在 ocr_engine._resolve_kind 里留作兼容别名,生产不再传,
所以断言口径必须跟着改成 preprocess_kind。

行级图上传时要按 record.product_name 决定退化类型:褶皱品类(白磅布三文治等)
→ 'form_nolines',否则 → 其它(无纺布→glare / 杂胶→redstamp / None)。
"""
import os
import sys
import io
import unittest
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class ShippingWrinkleRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, ShippingOrder, ShippingRecord
        init_db()
        # 白磅布三文治(褶皱品类)
        self.oid_wrap = ShippingOrder.create('2026-07-23', 'T')
        self.rid_wrap = ShippingRecord.create(
            '2026-07-23', 'T', '白磅布三文治', '黑色', '10', 'y', '', self.oid_wrap,
        )
        # 无纺布(非褶皱品类)
        self.oid_other = ShippingOrder.create('2026-07-23', 'T2')
        self.rid_other = ShippingRecord.create(
            '2026-07-23', 'T2', '无纺布', '白色', '10', 'y', '', self.oid_other,
        )
        from app import create_app
        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        _db.DB_PATH = self._orig
        os.unlink(self.tmp.name)

    def _login(self):
        with self.client.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()

    def _fake_png(self):
        from tests import fake_png_stream
        return fake_png_stream()

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_row_image_upload_uses_form_nolines_for_wrinkle_category(self, mock_factory):
        """行级图上传 + record 是「白磅布三文治」→ extract_text_with_conf 收到 preprocess_kind='form_nolines'。"""
        self._login()
        # mock 工厂返回的引擎:extract_text_with_conf / extract_text 都要拦截(异步线程会再调一次)
        mock_engine = mock.MagicMock()
        mock_engine.extract_text_with_conf.return_value = ('白磅布三文治 黑色 1.5m', 0.95)
        mock_engine.extract_text.return_value = '白磅布三文治 黑色 1.5m'
        mock_factory.return_value = mock_engine

        data = {'image': (self._fake_png(), 'label.png')}
        resp = self.client.post(
            f'/api/v1/shipping-orders/records/{self.rid_wrap}/images',
            data=data, content_type='multipart/form-data'
        )
        self.assertEqual(resp.status_code, 201, f'上传应成功,实际 {resp.get_json()}')
        img = resp.get_json()['images'][0]
        # 异步线程在调,所以要等
        from blueprints.shipping import _ASYNC_JOBS
        import time
        iid = img['image_id']
        deadline = time.time() + 5
        while time.time() < deadline and _ASYNC_JOBS.get(iid, {}).get('state') == 'processing':
            time.sleep(0.05)
        # 校验工厂被按 'paddleocr' 调用过(异步路径)
        called_names = [call.args[0] for call in mock_factory.call_args_list]
        self.assertIn('paddleocr', called_names,
            f'OCR 工厂应按 paddleocr 调用,实际 {called_names}')
        # 校验 extract_text_with_conf 收到 preprocess_kind='form_nolines'
        kinds = [
            c.kwargs.get('preprocess_kind')
            for c in mock_engine.extract_text_with_conf.call_args_list
        ]
        self.assertIn('form_nolines', kinds,
            f'extract_text_with_conf 应收到 preprocess_kind=form_nolines,实际调用:'
            f' {mock_engine.extract_text_with_conf.call_args_list}')

    @mock.patch('blueprints.shipping.get_ocr_engine')
    def test_row_image_upload_uses_glare_for_other_category(self, mock_factory):
        """行级图上传 + record 是「无纺布」→ preprocess_kind='glare'(反光抑制,不走分行 OCR)。"""
        self._login()
        mock_engine = mock.MagicMock()
        mock_engine.extract_text_with_conf.return_value = ('无纺布 白色 1.5m', 0.95)
        mock_engine.extract_text.return_value = '无纺布 白色 1.5m'
        mock_factory.return_value = mock_engine

        data = {'image': (self._fake_png(), 'label.png')}
        resp = self.client.post(
            f'/api/v1/shipping-orders/records/{self.rid_other}/images',
            data=data, content_type='multipart/form-data'
        )
        self.assertEqual(resp.status_code, 201, f'上传应成功,实际 {resp.get_json()}')
        img = resp.get_json()['images'][0]
        from blueprints.shipping import _ASYNC_JOBS
        import time
        iid = img['image_id']
        deadline = time.time() + 5
        while time.time() < deadline and _ASYNC_JOBS.get(iid, {}).get('state') == 'processing':
            time.sleep(0.05)
        # 校验 extract_text_with_conf 收到 preprocess_kind='glare'(而不是 form_nolines)
        kinds = [
            c.kwargs.get('preprocess_kind')
            for c in mock_engine.extract_text_with_conf.call_args_list
        ]
        self.assertNotIn('form_nolines', kinds,
            f'无纺布不该走 form_nolines 分行路径,实际 {kinds}')
        self.assertIn('glare', kinds,
            f'无纺布应走 glare 反光抑制路径,实际 {kinds}')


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