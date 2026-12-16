"""行级图接口接「退化类型门控」集成测试(loading)。

2026-12-05 更新:生产路由已从 CLAHE 开关 `apply_wrinkle_enhance=True` 改为退化类型参数
`preprocess_kind='form_nolines'`。装柜的 ai-judge 端点走共享的
`ocr_pipeline.RecordImageProcessor.extract_ocr`(blueprints/ocr_pipeline.py:183-185),
内部调的是 `extract_text_with_conf(..., preprocess_kind=...)` —— 不是 `extract_text`。

⚠️ 只 mock `extract_text` 会让 pipeline 拿到 MagicMock 并解包失败 →
   OCR 文字为空 → 端点直接 400「OCR 无文字，无法判断」。

测试 1 个:ai-judge endpoint + record 是「白磅布三文治」 →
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


class LoadingWrinkleRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db, LoadingOrder, LoadingOrderRecord, LoadingOrderImage, get_db
        init_db()
        # 临时 DB 上 init_db() 的加载柜图片迁移在 CREATE 之前跑,导致 sort_order
        # / source / record_pk 三列未建。补一下(测试-only,不动生产代码)。
        conn = get_db()
        cur = conn.cursor()
        for col_sql in [
            "ALTER TABLE loading_order_images ADD COLUMN source TEXT DEFAULT 'upload'",
            "ALTER TABLE loading_order_images ADD COLUMN record_pk INTEGER DEFAULT NULL",
            "ALTER TABLE loading_order_images ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0",
        ]:
            try:
                cur.execute(col_sql)
                conn.commit()
            except Exception:
                pass
        conn.close()
        # 白磅布三文治(褶皱品类)
        self.oid_wrap = LoadingOrder.create('2026-07-23', 'T')
        self.rid_wrap = LoadingOrderRecord.create(
            '2026-07-23', 'T', '白磅布三文治', '黑色', '10', 'y', '', self.oid_wrap,
        )
        # 关联一张图片(ai-judge 需要 image_id 存在)
        # 使用 PIL 生成最小 PNG,直接落盘以免走上传路径(上传不跑 OCR)
        from tests import fake_png_bytes
        # 保存到 upload/YYYY-MM/ 目录(跟 _save_one_uploaded_file 一致)
        from blueprints._helpers import get_upload_dir as _get_ud
        upload_dir, month_str = _get_ud()
        fname = 'loading_wrinkle_test.png'
        fpath = os.path.join(upload_dir, fname)
        with open(fpath, 'wb') as fh:
            fh.write(fake_png_bytes())
        # 显式传 sort_order=0 跳过 SELECT MAX(sort_order)
        self.image_id = LoadingOrderImage.create(
            order_pk=self.oid_wrap,
            file_path=fpath,
            original_name='label.png',
            source='upload',
            record_pk=self.rid_wrap,
            sort_order=0,
        )
        from app import create_app
        self.app = create_app()
        self.client = self.app.test_client()

    def tearDown(self):
        _db.DB_PATH = self._orig
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def _login(self):
        with self.client.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()

    @mock.patch('blueprints.loading.get_ocr_engine')
    def test_ai_judge_uses_form_nolines_for_wrinkle_category(self, mock_factory):
        """ai-judge endpoint + record 是「白磅布三文治」→ extract_text_with_conf 收到 preprocess_kind='form_nolines'。

        loading 行级上传不跑 OCR,所以走 ai-judge 端点;stored ocr_text 为空
        会触发 re-OCR,从而走到 extract_text_with_conf。
        """
        self._login()
        mock_engine = mock.MagicMock()
        mock_engine.extract_text.return_value = '白磅布三文治 黑色 1.5m'
        # 共享 pipeline 调的是 extract_text_with_conf(带 preprocess_kind)
        mock_engine.extract_text_with_conf.return_value = ('白磅布三文治 黑色 1.5m', 0.95)
        mock_engine.compare_single_record.return_value = {
            'match_status': 'green',
            'match_score': 95,
            'reason': 'test',
            'prompt_text': '',
            'raw_response': '',
        }
        # 让 AI_KEY 走通的最小 mock:显式设 API_KEY(避免 503)
        mock_engine.API_KEY = 'sk-fake-test-key'
        mock_factory.return_value = mock_engine

        resp = self.client.post(
            f'/api/v1/loading-orders/images/{self.image_id}/ai-judge'
        )
        self.assertEqual(resp.status_code, 200, f'ai-judge 应成功,实际 {resp.get_json()}')

        # 校验工厂被按 'paddleocr' 调用过(re-OCR 路径)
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