"""行级图接口接「退化类型门控」集成测试(inbound)。

2026-12-05 更新:生产路由已从 CLAHE 开关 `apply_wrinkle_enhance=True` 改为退化类型参数
`preprocess_kind='form_nolines'`。入库的行级图上传走共享的
`ocr_pipeline.RecordImageProcessor.extract_ocr`(blueprints/ocr_pipeline.py:183-185),
内部调的是 `extract_text_with_conf(..., preprocess_kind=...)` —— 不是 `extract_text`。

测试 1 个:行级图片上传 + record 是「白磅布三文治」 →
extract_text_with_conf 收到 preprocess_kind='form_nolines'。
"""
import os
import sys
import io
import unittest
import tempfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class InboundWrinkleRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, InboundOrder, InboundRecord
        init_db()
        # 白磅布三文治(褶皱品类)
        self.oid_wrap = InboundOrder.create('2026-07-23', 'T')
        self.rid_wrap = InboundRecord.create(
            self.oid_wrap, '白磅布三文治', '黑色', '10', 'y', '',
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

    @mock.patch('blueprints.inbound.get_ocr_engine')
    def test_row_image_upload_uses_form_nolines_for_wrinkle_category(self, mock_factory):
        """行级图上传 + record 是「白磅布三文治」→ extract_text_with_conf 收到 preprocess_kind='form_nolines'。

        inbound 的行级图片上传是同步跑 OCR(不像 shipping 走 _ASYNC_JOBS),
        所以上传返回后 extract_text_with_conf 已经被调用过,直接断言即可。
        """
        self._login()
        mock_engine = mock.MagicMock()
        mock_engine.extract_text.return_value = '白磅布三文治 黑色 1.5m'
        # 共享 pipeline 调的是 extract_text_with_conf(带 preprocess_kind)
        mock_engine.extract_text_with_conf.return_value = ('白磅布三文治 黑色 1.5m', 0.95)
        # 模拟 deepseek 调用,以免走真实 LLM(测试无关路径)
        mock_engine.compare_single_record.return_value = {
            'match_status': 'green',
            'match_score': 95,
            'reason': 'test',
            'prompt_text': '',
            'raw_response': '',
        }
        mock_factory.return_value = mock_engine

        data = {'image': (self._fake_png(), 'label.png')}
        resp = self.client.post(
            f'/api/v1/inbound-orders/records/{self.rid_wrap}/images',
            data=data, content_type='multipart/form-data'
        )
        self.assertEqual(resp.status_code, 201, f'上传应成功,实际 {resp.get_json()}')

        # 校验工厂被按 'paddleocr' 调用过(主路径)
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