"""入库页免 AI 比对标签图 + 移动端商品编号 回归测试 (2026-12-14)。

补齐入库页相对出货/装柜的最后一处功能缺口：
- 0105-0108(拷贝纸/日本纸/快巴纸/腊光纸)行的唯一图片入口 = 标签图端点,
  普通 /images 端点后端硬拦截;标签图落 inbound_images(source='copy_paper_label'),
  不跑 OCR/AI,PC 独立渲染块 + 移动端缩略图。
- 移动端入库详情页按 PC 同口径显示商品编号。
"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db
from tests import fake_png_bytes
from tests.tempdb_helpers import TempDbTestCase


class _InboundNoAiBase(TempDbTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.upload_dir = os.path.join(self.tmp.name, 'upload')
        self.ebak_dir = os.path.join(self.tmp.name, 'ebak')
        os.makedirs(self.upload_dir, exist_ok=True)
        os.makedirs(self.ebak_dir, exist_ok=True)

        self._orig_db_path = _db.DB_PATH
        _db.DB_PATH = self._temp_path
        from models import init_db
        init_db()
        self._anchor(_db)

        from app import create_app
        self.client = create_app().test_client()
        # 登录态必须指向真实 staff,否则页面端点会 302 到 /login
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('noai-tester', '调度')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

        patchers = [
            mock.patch('blueprints.inbound._get_upload_dir',
                       return_value=(self.upload_dir, '2026-12')),
            mock.patch('blueprints._helpers.backup_to_ebak',
                       side_effect=lambda *a, **k: None),
            mock.patch('blueprints._helpers.EBAK_UPLOAD_ROOT', self.ebak_dir),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def _order(self, day='2026-09-16'):
        from models import InboundOrder
        return InboundOrder.create(day, '供应商T')

    def _record(self, oid, name='拷贝纸', spec='30g', unit='令'):
        from models import InboundRecord
        return InboundRecord.create(oid, name, spec, '10', unit, '')

    def _upload_label(self, rid):
        return self.client.post(
            '/api/v1/inbound-orders/records/%s/copy-paper-images' % rid,
            data={'source': 'label',
                  'image': (io.BytesIO(fake_png_bytes()), 'label.png')},
            content_type='multipart/form-data')


class NoAiLabelEndpointTests(_InboundNoAiBase):
    def test_label_upload_writes_copy_paper_label_source(self):
        oid = self._order()
        rid = self._record(oid)
        res = self._upload_label(rid)
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        data = res.get_json()
        self.assertTrue(data['success'])
        self.assertEqual(data['image']['source'], 'copy_paper_label')

        from models import InboundImage
        imgs = InboundImage.get_by_record(rid)
        self.assertEqual(len(imgs), 1)
        self.assertEqual(imgs[0]['source'], 'copy_paper_label')
        self.assertEqual(imgs[0]['record_pk'], rid)

    def test_normal_images_endpoint_rejects_no_ai_row(self):
        oid = self._order()
        rid = self._record(oid)
        res = self.client.post(
            '/api/v1/inbound-orders/records/%s/images' % rid,
            data={'image': (io.BytesIO(fake_png_bytes()), 'a.png')},
            content_type='multipart/form-data')
        self.assertEqual(res.status_code, 400)
        self.assertIn('非 OCR 类', res.get_json()['error'])

    def test_label_upload_rejected_on_locked_order(self):
        from models import get_db
        oid = self._order()
        rid = self._record(oid)
        conn = get_db()
        conn.execute('UPDATE inbound_orders SET is_locked=1 WHERE id=?', (oid,))
        conn.commit()
        res = self._upload_label(rid)
        self.assertEqual(res.status_code, 403)
        self.assertIn('锁定', res.get_json()['error'])

    def test_label_upload_accepts_mobile_file_field(self):
        """移动端 handler 用 file 字段名而不是 image。"""
        oid = self._order()
        rid = self._record(oid)
        res = self.client.post(
            '/api/v1/inbound-orders/records/%s/copy-paper-images' % rid,
            data={'source': 'label',
                  'file': (io.BytesIO(fake_png_bytes()), 'm.png')},
            content_type='multipart/form-data')
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        self.assertTrue(res.get_json()['success'])


class NoAiLabelRenderTests(_InboundNoAiBase):
    def _page(self):
        return self.client.get(
            '/inbound-records?start_date=2026-09-16&end_date=2026-09-16'
        ).get_data(as_text=True)

    def test_pc_row_shows_label_btn_and_hides_normal_btn(self):
        oid = self._order()
        rid = self._record(oid)
        html = self._page()
        self.assertIn('no-ai-label-btn', html)
        self.assertIn("openNoAiLabelUpload('%s','%s','label')" % (rid, oid), html)
        self.assertIn('/static/js/no_ai_label.js', html)
        # 该行普通 🖼️ 按钮必须隐藏（避免走被硬拦截的 /images 端点）
        self.assertNotIn('data-record-id="%s" title="上传图片到此商品' % rid, html)

    def test_pc_label_image_rendered_in_separate_block(self):
        oid = self._order()
        rid = self._record(oid)
        self._upload_label(rid)
        html = self._page()
        self.assertIn('img-item-copy-paper-label', html)
        self.assertIn('copy-paper-label-del-btn', html)

    def test_mobile_row_shows_label_btn_and_product_code(self):
        from models import Product
        oid = self._order()
        rid = self._record(oid)
        Product.create('02109988', '拷贝纸', self._category_id(),
                       specification='30g', base_unit='y')
        html = self.client.get('/m/inbound/order/%s' % oid).get_data(as_text=True)
        self.assertIn('m-no-ai-label-btn', html)
        self.assertIn('data-record-id="%s"' % rid, html)
        self.assertIn('/api/v1/inbound-orders/records/', html)
        self.assertIn('m-product-code', html)
        self.assertIn('02109988', html)
        # 免 AI 行隐藏普通拍照入口
        self.assertNotIn('data-action="capture"', html)

    def _category_id(self):
        from models import get_db
        conn = get_db()
        cur = conn.cursor()
        cur.execute("INSERT INTO product_categories "
                    "(category_code, category_name, parent_id, level) "
                    "VALUES ('T9101', '测试纸类', NULL, 1)")
        conn.commit()
        cid = cur.lastrowid
        conn.close()
        return cid


if __name__ == '__main__':
    unittest.main()
