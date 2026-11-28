# -*- coding: utf-8 -*-
"""库存页「换算支数」列 —— 按 product_units 的 YPP 把码数换算成支数。

覆盖:
  1. pieces_equivalent 的整支 / 散码 / 负库存 / 无 YPP 边界
  2. /stock 页面新增列:每行数值正确，非码基商品显示 —
  3. ⭐ unit='支' 但实为码数的历史行 —— 不能按 base_unit 分流
  4. 空表 colspan 跟随新列数
  5. /api/v1/stock 行里带 ypp / pieces_hint（页面与 API 同口径）

跑法:python -m pytest tests/test_stock_pieces.py -q --tb=short -p no:warnings
"""
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class StockPiecesColumnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        cls.tmp.close()
        cls._orig = _db.DB_PATH
        _db.DB_PATH = cls.tmp.name

        from app import create_app
        cls.app = create_app()
        cls.app.config['TESTING'] = True

        from models import ProductStock, Warehouse
        from models.products import Product, ProductCategory, ProductUnit
        from models.tasks_flow import StaffDB

        cls.staff_id = int(StaffDB.create('测试员', '文员', is_active=1)['id'])
        cls.wid = int(Warehouse.get_default()['id'])
        cat = ProductCategory.create('PC', '换算支数', None, 1, 1)

        # 3650 码 / 36.5 码每支 = 100 支（整除）
        cls.p_exact = Product.create('SKU-P1', '码基布', cat,
                                     specification='1.0黑', base_unit='码')
        ProductUnit.create('码基布', 3650, True, spec_keyword='1.0黑')
        ProductStock.set_quantity(cls.wid, cls.p_exact, 3650)
        ProductStock.set_tracking(cls.wid, cls.p_exact, 1)

        # 243 码 / 43 码每支 = 5 支 + 28 码；⚠️ base_unit 故意写 '支'
        cls.p_remainder = Product.create('SKU-P2', '码基布', cat,
                                         specification='0.4黑', base_unit='支')
        ProductUnit.create('码基布', 4300, True, spec_keyword='0.4黑')
        ProductStock.set_quantity(cls.wid, cls.p_remainder, 243)
        ProductStock.set_tracking(cls.wid, cls.p_remainder, 1)

        # 没配 YPP —— 新列显示 —
        cls.p_plain = Product.create('SKU-P3', '普通布', cat,
                                     specification='2.0米', base_unit='码')
        ProductStock.set_quantity(cls.wid, cls.p_plain, 10)
        ProductStock.set_tracking(cls.wid, cls.p_plain, 1)

        # 负库存（超卖）—— 不能显示成 "0支+-x码"
        cls.p_neg = Product.create('SKU-P4', '码基布', cat,
                                   specification='1.2白', base_unit='码')
        ProductUnit.create('码基布', 2000, True, spec_keyword='1.2白')
        ProductStock.set_quantity(cls.wid, cls.p_neg, -50)
        ProductStock.set_tracking(cls.wid, cls.p_neg, 1)

    @classmethod
    def tearDownClass(cls):
        _db.DB_PATH = cls._orig
        for ext in ('', '-wal', '-shm'):
            p = cls.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def setUp(self):
        self.client = self.app.test_client()
        with self.client.session_transaction() as s:
            s['operator_id'] = self.staff_id

    def _rows(self, html):
        """抽出页面每行 data-pid 与该行所有 td 的纯文本。"""
        out = {}
        for tr in re.findall(r'<tr class="stk-row"[^>]*>.*?</tr>', html, re.S):
            pid = re.search(r'data-pid="(\d+)"', tr).group(1)
            tds = [re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', td)).strip()
                   for td in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
            out[pid] = tds
        return out

    # ── 1. 纯函数边界 ────────────────────────────────────────────
    def test_pieces_equivalent_formats(self):
        from blueprints._helpers import pieces_equivalent
        self.assertEqual(pieces_equivalent(3650, 36.5), '100支')
        self.assertEqual(pieces_equivalent(243, 43), '5支+28码')
        self.assertEqual(pieces_equivalent(0, 36.5), '0支')
        self.assertEqual(pieces_equivalent(-50, 20), '-2支+10码')
        self.assertEqual(pieces_equivalent(100, 0), '')
        self.assertEqual(pieces_equivalent(None, 36.5), '')

    # ── 2. 页面 ──────────────────────────────────────────────────
    def test_page_shows_pieces_column(self):
        html = self.client.get('/stock?only_tracking=1&page=1').get_data(as_text=True)
        self.assertIn('换算支数', html)
        rows = self._rows(html)
        self.assertEqual(rows[str(self.p_exact)][6], '100支')
        # ⭐ 尽管 base_unit='支'，仍按 YPP 换算而不是直接把 243 当支数
        self.assertEqual(rows[str(self.p_remainder)][6], '5支+28码')
        self.assertEqual(rows[str(self.p_plain)][6], '—')
        self.assertEqual(rows[str(self.p_neg)][6], '-2支+10码')

    def test_header_and_cell_count_aligned(self):
        html = self.client.get('/stock?only_tracking=1').get_data(as_text=True)
        head = re.search(r'<thead>.*?</thead>', html, re.S).group(0)
        self.assertEqual(len(re.findall(r'<th\b', head)), 10)
        rows = self._rows(html)
        self.assertTrue(rows)
        for tds in rows.values():
            self.assertEqual(len(tds), 10)

    def test_empty_state_colspan(self):
        html = self.client.get('/stock?q=这个SKU不存在').get_data(as_text=True)
        self.assertIn('colspan="10"', html)

    # ── 3. API 同口径 ────────────────────────────────────────────
    def test_api_exposes_pieces_fields(self):
        d = self.client.get('/api/v1/stock?only_tracking=1&page_size=500').get_json()
        by_pid = {r['product_id']: r for r in d['rows']}
        self.assertEqual(by_pid[self.p_exact]['ypp'], 36.5)
        self.assertEqual(by_pid[self.p_exact]['pieces_hint'], '100支')
        self.assertEqual(by_pid[self.p_remainder]['pieces_hint'], '5支+28码')
        self.assertEqual(by_pid[self.p_plain]['pieces_hint'], '')


if __name__ == '__main__':
    unittest.main()
