"""装柜明细 —— 商品编号列 + 悬浮读取 product.aux_unit 原文。

2026-11-24:三页(出货/入库/装柜)编号悬浮提示统一口径——
只显示 `product.aux_unit` 原文(如 "1支=46码"),不显示 YPP 算出来的支数/件数。
装柜页此前没有编号列,本轮补齐为 10 列(序号/重点/编号/品名/规格/数量/单位/备注/辅助提示/操作)。
"""
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class _TempDb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()
        from app import create_app
        self.client = create_app().test_client()
        from models.tasks_flow import StaffDB
        sid = StaffDB.create('test', '调度')['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def _category_id(self):
        from models import get_db
        self._cat_seq = getattr(self, '_cat_seq', 0) + 1
        conn = get_db()
        cur = conn.cursor()
        cur.execute("INSERT INTO product_categories (category_code, category_name, parent_id, level) "
                    "VALUES (?, '装柜测试大类', NULL, 1)",
                    ('L%d' % self._cat_seq,))
        conn.commit()
        cid = cur.lastrowid
        conn.close()
        return cid

    def _product(self, code, name, spec, aux_unit=''):
        from models import Product
        Product.create(code, name, self._category_id(), specification=spec,
                       base_unit='y', aux_unit=aux_unit)
        return code

    def _render_one(self, customer, name, spec, with_product=True, aux_unit=''):
        from models import LoadingOrder, LoadingOrderRecord
        if with_product:
            self._product('02100131', name, spec, aux_unit=aux_unit)
        oid = LoadingOrder.create('2026-08-13', customer)
        LoadingOrderRecord.create(date='', customer='', product_name=name,
                                  specification=spec, quantity='10', unit='y',
                                  remark='', order_pk=oid)
        return self.client.get(
            '/loading-orders?start_date=2026-08-13&end_date=2026-08-13'
        ).get_data(as_text=True)

    def _read_template(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            'templates', 'loading-orders.html')
        with io.open(path, encoding='utf-8') as f:
            return f.read()


class LoadingProductCodeRenderTests(_TempDb):
    """页面渲染:编号列在品名前;徽章 title 是 product.aux_unit 原文。"""

    def test_code_column_header_before_product_name(self):
        html = self._render_one('客户A', '环保杂胶', '1.0白中')
        code_th = html.find('<th class="product-code-col"')
        name_th = html.find('>品名</th>')
        self.assertGreater(code_th, -1, '装柜页应有「商品编号」表头')
        self.assertGreater(name_th, -1)
        self.assertLess(code_th, name_th, '编号列必须在品名之前')

    def test_code_badge_hover_shows_raw_aux_unit(self):
        html = self._render_one('客户B', '环保杂胶', '1.0白中',
                                aux_unit='1支=46码')
        badge = '<span class="product-code-badge" title="'
        self.assertIn(badge, html)
        self.assertEqual(html.split(badge, 1)[1].split('"', 1)[0],
                         '辅单位：1支=46码')

    def test_unfilled_aux_unit_has_explicit_hint(self):
        html = self._render_one('客户C', '环保杂胶', '1.0白中')
        self.assertIn(
            '<span class="product-code-badge" title="该商品未填辅单位">02100131</span>',
            html)

    def test_unmatched_shows_dash(self):
        html = self._render_one('客户D', '没建档的商品', '1.0白中',
                                with_product=False)
        self.assertIn('<td class="product-code-cell">—</td>', html)

    def test_template_js_helpers_and_column_order(self):
        tpl = self._read_template()
        self.assertIn('function productUnitTipText(auxUnit)', tpl,
            '悬浮提示应读 product.aux_unit 原文')
        self.assertIn('function loadingCodeBadgeHtml(code, auxUnit)', tpl,
            '应有装柜页编号徽章构造函数')
        self.assertIn('window.productCodeBadgeHtml = function(', tpl,
            '共享弹窗新增行也要挂辅单位悬浮提示')
        self.assertIn(
            "'<td class=\"product-code-cell\">' + loadingCodeBadgeHtml(rec.product_code, rec.product_aux_unit) + '</td>' +",
            tpl, 'buildLoadingRecordRow 应在品名前插入编号列')
        self.assertIn('var name = tds[3].textContent.trim();', tpl,
            '行内编辑列序需随新增编号列右移一位')
        self.assertIn('colspan="10"', tpl, '快速添加行应跨 10 列')
        self.assertIn('colspan="6"', tpl, '汇总行首格应跨 6 列(5+新增编号列)')


class LoadingProductCodeApiTests(_TempDb):
    """REST:单条 / 批量新增 / 修改都要回传编号和 aux_unit。"""

    def test_add_record_returns_code_and_aux(self):
        from models import LoadingOrder
        self._product('02100131', '环保杂胶', '1.0白中', aux_unit='1支=46码')
        oid = LoadingOrder.create('2026-08-13', '客户E')
        res = self.client.post(
            f'/api/v1/loading-orders/{oid}/records',
            json={'product_name': '环保杂胶', 'specification': '1.0白中',
                  'quantity': '10', 'unit': 'y', 'remark': ''})
        self.assertEqual(res.status_code, 201)
        rec = res.get_json()['record']
        self.assertEqual(rec['product_code'], '02100131')
        self.assertEqual(rec['product_aux_unit'], '1支=46码')

    def test_batch_add_returns_code_and_aux(self):
        from models import LoadingOrder
        self._product('02100131', '环保杂胶', '1.0白中', aux_unit='1支=46码')
        oid = LoadingOrder.create('2026-08-13', '客户F')
        res = self.client.post(
            f'/api/v1/loading-orders/{oid}/records/batch',
            json={'records': [{'product_name': '环保杂胶', 'specification': '1.0白中',
                               'quantity': '10', 'unit': 'y', 'remark': ''}]})
        self.assertEqual(res.status_code, 201)
        rec = res.get_json()['records'][0]
        self.assertEqual(rec['product_code'], '02100131')
        self.assertEqual(rec['product_aux_unit'], '1支=46码')

    def test_update_record_recomputes_code_and_aux(self):
        from models import LoadingOrder, LoadingOrderRecord
        self._product('02100131', '环保杂胶', '1.0白中', aux_unit='1支=46码')
        self._product('02100137', '环保杂胶', '1.0白中加面', aux_unit='1支=52码')
        oid = LoadingOrder.create('2026-08-13', '客户G')
        rid = LoadingOrderRecord.create(
            date='', customer='', product_name='环保杂胶',
            specification='1.0白中', quantity='10', unit='y',
            remark='', order_pk=oid)
        res = self.client.put(
            f'/api/v1/loading-orders/records/{rid}',
            json={'product_name': '环保杂胶', 'specification': '1.0白中加面',
                  'quantity': '10', 'unit': 'y', 'remark': ''})
        self.assertEqual(res.status_code, 200)
        rec = res.get_json()['record']
        self.assertEqual(rec['product_code'], '02100137')
        self.assertEqual(rec['product_aux_unit'], '1支=52码')


if __name__ == '__main__':
    unittest.main(verbosity=2)
