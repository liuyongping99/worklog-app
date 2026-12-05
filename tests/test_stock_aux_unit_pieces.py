# -*- coding: utf-8 -*-
"""库存页「换算支数」第二路依据：按支算无纺布读 product.aux_unit 的「1支=N码」。

拍板范围（2026-12-04）：仅 category_id=122，YPP 优先，格式不干净不猜，
显示沿用「整数支 + 余码」。主数据 product_units / 运单页 YPP 口径一律不动。

覆盖:
  1. 严格解析：干净格式 / 空格 / 小数 / kg 与截断串等脏格式 / 空值
  2. 页面：整除 / 余码 / 库存单位本就是「支」/ 脏格式 / 其它分类不启用
  3. YPP 优先：已配码基的商品仍走 product_units，不被 aux_unit 覆盖
  4. API：pieces_hint / pieces_basis / pieces_source，且 ypp 字段语义不变
"""
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class StockAuxUnitPiecesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        cls.tmp.close()
        cls._orig_db_path = _db.DB_PATH
        _db.DB_PATH = cls.tmp.name

        from app import create_app
        cls.app = create_app()
        cls.app.config['TESTING'] = True

        from models import ProductStock, Warehouse
        from models.products import Product, ProductCategory, ProductUnit
        from models.tasks_flow import StaffDB

        cls.staff_id = int(StaffDB.create('aux-测试员', '文员', is_active=1)['id'])
        cls.wid = int(Warehouse.get_default()['id'])
        cls.cat_aux = int(ProductCategory.create('020407', '按支算无纺布', None, 1, 1))
        cls.cat_other = int(ProductCategory.create('9999', '其它分类', None, 1, 2))
        # 临时库是自增 id，不会刚好等于生产的 122 —— 把范围常量指到测试分类
        cls._cat_patch = patch('blueprints.stock.AUX_UNIT_PIECE_CATEGORY_ID', cls.cat_aux)
        cls._cat_patch.start()

        def add(code, name, cat, aux_unit, qty, base_unit='码'):
            pid = Product.create(code, name, cat, specification='1.5M',
                                 base_unit=base_unit, aux_unit=aux_unit)
            ProductStock.set_quantity(cls.wid, pid, qty)
            ProductStock.set_tracking(cls.wid, pid, 1)
            return pid

        cls.p_exact = add('A1', '无纺布100G白', cls.cat_aux, '1支=175码', 5775)       # 33支
        cls.p_remainder = add('A2', '无纺布200G白', cls.cat_aux, '1支=88码', 18320)  # 208支+16码
        cls.p_unit = add('A3', '无纺布-9G白', cls.cat_aux,
                         '1支=850.340136码', 71, base_unit='支')                    # 71支
        cls.p_dirty = add('A4', '无纺布脏格式', cls.cat_aux, '1支=36kg=750码', 750)  # —
        cls.p_decimal = add('A5', '无纺布小数', cls.cat_aux, ' 1支 = 58.5码 ', 117)  # 2支
        cls.p_other = add('B1', '其它分类布', cls.cat_other, '1支=100码', 500)        # — 范围隔离
        cls.p_ypp = add('C1', '码基优先布', cls.cat_aux, '1支=175码', 1000)
        ProductUnit.create('码基优先布', 10000, True)   # 100 码/支 → 10支（不是 1000/175）

    @classmethod
    def tearDownClass(cls):
        cls._cat_patch.stop()
        _db.DB_PATH = cls._orig_db_path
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
        out = {}
        for tr in re.findall(r'<tr class="stk-row"[^>]*>.*?</tr>', html, re.S):
            pid = re.search(r'data-pid="(\d+)"', tr).group(1)
            tds = [re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', td)).strip()
                   for td in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
            out[pid] = tds
        return out

    # ── 1. 严格解析 ────────────────────────────────────────────
    def test_parser_only_accepts_clean_format(self):
        from blueprints.stock import _aux_unit_yards_per_piece as parse
        self.assertEqual(parse('1支=310码'), 310.0)
        self.assertEqual(parse(' 1支 = 58.5码 '), 58.5)
        self.assertEqual(parse('1支=850.340136码'), 850.340136)
        # 脏格式 / 单位错配 / 截断串 / 空值 —— 一律不猜
        for bad in ('1支=36kg=750码', '1支=36kg=550.038:',
                    '1支=445.494(320.0827', '1支=100张', '1支=0码',
                    '2支=310码', '1支=310', '', None):
            self.assertEqual(parse(bad), 0.0, '不该解析: %r' % bad)

    # ── 2. 页面 ────────────────────────────────────────────────
    def test_page_shows_aux_unit_pieces(self):
        html = self.client.get(
            '/stock?only_tracking=1&page=1&category_id=%d' % self.cat_aux
        ).get_data(as_text=True)
        rows = self._rows(html)
        self.assertEqual(rows[str(self.p_exact)][6], '33支')
        self.assertEqual(rows[str(self.p_remainder)][6], '208支+16码')
        self.assertEqual(rows[str(self.p_unit)][6], '71支')
        self.assertEqual(rows[str(self.p_dirty)][6], '—')
        self.assertEqual(rows[str(self.p_decimal)][6], '2支')
        # 换算依据写进 title，方便现场核对
        self.assertIn('175码/支', html)
        self.assertIn('product.aux_unit', html)

    def test_other_category_is_not_touched(self):
        html = self.client.get('/stock?only_tracking=1&page_size=500').get_data(as_text=True)
        rows = self._rows(html)
        self.assertEqual(rows[str(self.p_other)][6], '—')

    def test_ypp_still_wins(self):
        html = self.client.get(
            '/stock?only_tracking=1&page=1&category_id=%d' % self.cat_aux
        ).get_data(as_text=True)
        rows = self._rows(html)
        # 1000 码 ÷ 100 码/支 = 10支；若被 aux_unit 的 175 覆盖会变成 5支+125码
        self.assertEqual(rows[str(self.p_ypp)][6], '10支')

    # ── 3. API 同口径 ──────────────────────────────────────────
    def test_api_exposes_basis_and_source(self):
        d = self.client.get('/api/v1/stock?only_tracking=1&page_size=500').get_json()
        by_pid = {r['product_id']: r for r in d['rows']}
        exact = by_pid[self.p_exact]
        self.assertEqual(exact['pieces_hint'], '33支')
        self.assertEqual(exact['pieces_basis'], 175.0)
        self.assertEqual(exact['pieces_source'], 'product.aux_unit')
        self.assertEqual(exact['ypp'], 0)             # 既有字段语义不变
        self.assertEqual(by_pid[self.p_unit]['pieces_source'], '库存单位即支')
        self.assertEqual(by_pid[self.p_unit]['pieces_hint'], '71支')
        self.assertEqual(by_pid[self.p_dirty]['pieces_hint'], '')
        self.assertEqual(by_pid[self.p_other]['pieces_source'], 'product_units 码基')
        ypp_row = by_pid[self.p_ypp]
        self.assertEqual(ypp_row['ypp'], 100.0)
        self.assertEqual(ypp_row['pieces_basis'], 100.0)
        self.assertEqual(ypp_row['pieces_source'], 'product_units 码基')


if __name__ == '__main__':
    unittest.main()
