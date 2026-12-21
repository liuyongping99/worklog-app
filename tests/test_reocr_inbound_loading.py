# -*- coding: utf-8 -*-
"""入库/装柜 re-ocr 端点测试 (2026-12-21)。

三页前端共享 bindReOcrButtons 已在调 /re-ocr，但此前只有出货页有端点，
入库/装柜点「OCR」按钮必 404。本测试锁住两页端点与出货同构：
  - 端点存在(不再 404) + 200 完整响应
  - 404 / 400(无 record_pk) / 403(锁单) 各 error 分支
  - 写 append-only record_ocr 事件(record_source 正确)
  - 强制 use_cached=False(不吃旧 OCR 缓存)
  - 绿牌不变量(cap_local_green)
"""
import os
import sys
import shutil
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402

from tests.test_shipping_re_ocr import _stub_paddle, _test_operator_id  # noqa: E402


def _make_fixture(kind):
    """按页别建临时库 + 订单/明细/图片，返回 (client, iid, oid, models)。"""
    from models import init_db
    init_db()
    if kind == 'inbound':
        from models import InboundOrder, InboundRecord, InboundImage
        oid = InboundOrder.create('2026-12-21', '测试供应商')
        rid = InboundRecord.create(oid, '环保杂胶', '1.2黑色', '100', '码', '')
        def mk_img(record_pk):
            return InboundImage.create(order_pk=oid, file_path=FP,
                                       original_name='label.png', source='upload',
                                       record_pk=record_pk)
        ImageModel, ImageCls = InboundImage, InboundImage
        prefix, source = '/api/v1/inbound-orders', 'inbound'
    else:
        from models import LoadingOrder, LoadingOrderRecord, LoadingOrderImage
        oid = LoadingOrder.create('2026-12-21', '测试客户')
        rid = LoadingOrderRecord.create('2026-12-21', '测试客户', '环保杂胶',
                                        '1.2黑色', '100', '码', '', oid)
        def mk_img(record_pk):
            return LoadingOrderImage.create(order_pk=oid, file_path=FP,
                                            original_name='label.png', source='upload',
                                            record_pk=record_pk)
        ImageModel, ImageCls = LoadingOrderImage, LoadingOrderImage
        prefix, source = '/api/v1/loading-orders', 'loading'

    iid = mk_img(rid)
    return oid, rid, iid, mk_img, ImageCls, prefix, source


class ReOcrParityTests(unittest.TestCase):
    """两页 re-ocr 端点同构验证（抽象基类，不直接收集）。"""

    KIND = None
    MODULE = None
    __test__ = False  # 防止 pytest 把抽象基类当测试用例收集

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig_db = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        global FP
        self.img_dir = tempfile.mkdtemp()
        FP = os.path.join(self.img_dir, 'label.png')

        from PIL import Image  # noqa: E402
        Image.new('RGB', (200, 200), 'white').save(FP, 'PNG')

        (self.oid, self.rid, self.iid, self.mk_img,
         self.ImageCls, self.prefix, self.source) = _make_fixture(self.KIND)

        from app import create_app  # noqa: E402
        self.app = create_app()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sess:
            sess['operator_id'] = _test_operator_id()

        # 统一 mock processor.extract_ocr：白图走真 PaddleOCR 无文字，
        # 测试目的是端点契约而非 OCR 引擎本身。
        self._proc_patch = mock.patch.object(
            __import__(self.MODULE, fromlist=['x']), f'{self.KIND}_processor')
        self.mock_proc = self._proc_patch.start()
        self.mock_proc.extract_ocr.return_value = {
            'ocr_text': '品名:环保杂胶\n厚度:1.2mm', 'bg_color': None,
            'avg_conf': 0.9, 'from_cache': False,
        }
        self.addCleanup(self._proc_patch.stop)

        # 同样 mock 模块级 match_label_to_row（两页 import 到各自命名空间，
        # patch _helpers 不生效），默认返回 yellow。
        self._match_patch = mock.patch.object(
            __import__(self.MODULE, fromlist=['x']), 'match_label_to_row')
        self.mock_match = self._match_patch.start()
        self.mock_match.return_value = ('yellow', 0.8, '本地模糊匹配')
        self.addCleanup(self._match_patch.stop)

    def tearDown(self):
        _db.DB_PATH = self._orig_db
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass
        shutil.rmtree(self.img_dir, ignore_errors=True)

    def test_endpoint_exists_returns_200(self):
        """端点不再 404；成功响应结构与出货同构。"""
        resp = self.client.post(f'{self.prefix}/images/{self.iid}/re-ocr')
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        data = resp.get_json()
        self.assertTrue(data['success'])
        self.assertEqual(data['image_id'], self.iid)
        self.assertIn(data['match_status'], ('green', 'yellow', 'red'))
        self.assertEqual(data['match_source'], 'local_fuzzy')
        self.assertIn('bg_color', data)

    def test_nonexistent_image_returns_404(self):
        resp = self.client.post(f'{self.prefix}/images/999999/re-ocr')
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(resp.get_json()['success'])

    def test_image_without_record_pk_returns_400(self):
        """订单级图(record_pk=NULL) -> 400。"""
        order_img_id = self.mk_img(None)
        resp = self.client.post(f'{self.prefix}/images/{order_img_id}/re-ocr')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('未关联商品行', resp.get_json()['error'])

    def test_locked_order_returns_403(self):
        """锁单 -> 403（与 fuzzy-match 同口径）。"""
        from models import get_db
        conn = get_db()
        try:
            if self.KIND == 'inbound':
                conn.execute('UPDATE inbound_orders SET is_locked=1 WHERE id=?', (self.oid,))
            else:
                conn.execute('UPDATE loading_orders SET is_locked=1 WHERE id=?', (self.oid,))
            conn.commit()
        finally:
            conn.close()
        resp = self.client.post(f'{self.prefix}/images/{self.iid}/re-ocr')
        self.assertEqual(resp.status_code, 403)
        self.assertIn('已锁定', resp.get_json()['error'])

    def test_empty_ocr_text_returns_400(self):
        self.mock_proc.extract_ocr.return_value = {
            'ocr_text': '   ', 'bg_color': None,
            'avg_conf': 0.9, 'from_cache': False,
        }
        resp = self.client.post(f'{self.prefix}/images/{self.iid}/re-ocr')
        self.assertEqual(resp.status_code, 400)
        self.assertIn('OCR 无文字', resp.get_json()['error'])

    def test_writes_record_ocr_event_with_correct_source(self):
        """成功后写 1 条 record_ocr，record_source 与页别一致。"""
        from models import OcrMatchEvent
        resp = self.client.post(f'{self.prefix}/images/{self.iid}/re-ocr')
        self.assertEqual(resp.status_code, 200)
        events = OcrMatchEvent.get_by_image(self.iid)
        rec = [e for e in events if e['event_type'] == 'record_ocr']
        self.assertEqual(len(rec), 1)
        self.assertEqual(rec[0]['record_source'], self.source)
        self.assertEqual(rec[0]['ai_engine'], 'local_fuzzy')

    def test_forces_use_cached_false(self):
        """强制重跑：use_cached=False（不吃旧结果）。"""
        resp = self.client.post(f'{self.prefix}/images/{self.iid}/re-ocr')
        self.assertEqual(resp.status_code, 200)
        kwargs = self.mock_proc.extract_ocr.call_args.kwargs
        self.assertEqual(kwargs['image_id'], self.iid)
        self.assertFalse(kwargs['use_cached'])

    def test_no_local_green(self):
        """绿牌不变量：本地判定返回 green 时被 cap 为非 green。"""
        self.mock_match.return_value = ('green', 0.99, '完美匹配')
        resp = self.client.post(f'{self.prefix}/images/{self.iid}/re-ocr')
        self.assertEqual(resp.status_code, 200)
        self.assertNotEqual(resp.get_json()['match_status'], 'green')


class InboundReOcrTests(ReOcrParityTests):
    __test__ = True  # 覆盖父类 False
    KIND = 'inbound'
    MODULE = 'blueprints.inbound'


class LoadingReOcrTests(ReOcrParityTests):
    __test__ = True  # 覆盖父类 False
    KIND = 'loading'
    MODULE = 'blueprints.loading'


if __name__ == '__main__':
    unittest.main()
