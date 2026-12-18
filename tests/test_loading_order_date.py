# -*- coding: utf-8 -*-
"""装柜备注弹框补日期框：后端 date 分支行为契约（2026-12-17）

覆盖：
  1. LoadingOrder.set_date —— 同组不变 / 换组 MAX+1 重排 / 客户为空可改
  2. PATCH 复合分支 order_note+customer+date —— 原子更新三字段 + 单号重排
  3. PATCH 复合分支客户空串 —— 允许（装柜客户可空，与出货/入库不同）
  4. PATCH 单 date 分支
  5. 锁定态守卫 —— 复合分支与单 date 分支都 403
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db  # noqa: E402


class _Base(unittest.TestCase):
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
        sid = StaffDB.create('测试-文员', '文员', is_active=1)['id']
        with self.client.session_transaction() as s:
            s['operator_id'] = sid

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass

    def sql(self, q, params=()):
        conn = sqlite3.connect(_db.DB_PATH)
        try:
            return conn.execute(q, params).fetchall()
        finally:
            conn.close()

    def _order(self, date='2026-12-16', customer='ACME', note=''):
        from models import LoadingOrder
        oid = LoadingOrder.create(date, customer)
        if note:
            LoadingOrder.set_note(oid, note)
        return oid

    def _row(self, oid):
        return self.sql(
            'SELECT date, customer, order_num, order_note, is_locked '
            'FROM loading_orders WHERE id = ?', (oid,))[0]


class LoadingOrderSetDateTests(_Base):
    def test_same_date_unchanged_keeps_order_num(self):
        """同组保存备注不改日期：单号不能被顶到组尾。"""
        from models import LoadingOrder
        oid = self._order('2026-12-16', 'ACME', '旧备注')
        before = self._row(oid)
        r = LoadingOrder.set_date(oid, '2026-12-16')
        self.assertTrue(r['success'])
        self.assertTrue(r.get('unchanged'))
        self.assertEqual(self._row(oid)[2], before[2], '同组单号不变')

    def test_new_date_reorders_to_max_plus_one(self):
        """换日期：单号取新组 MAX+1。"""
        from models import LoadingOrder
        oid1 = self._order('2026-12-16', 'ACME')
        oid2 = self._order('2026-12-17', 'ACME')
        self.assertEqual(self._row(oid2)[2], 1, '新组首个单号为1')
        r = LoadingOrder.set_date(oid1, '2026-12-17')
        self.assertTrue(r['success'])
        self.assertEqual(r['order_num'], 2, '换组取 MAX+1')
        self.assertEqual(self._row(oid1)[0], '2026-12-17')
        self.assertEqual(self._row(oid1)[2], 2)

    def test_empty_customer_can_change_date(self):
        """装柜客户可为空：空客户单也能改日期并重排。"""
        from models import LoadingOrder
        oid = self._order('2026-12-16', '')
        r = LoadingOrder.set_date(oid, '2026-12-18')
        self.assertTrue(r['success'])
        self.assertEqual(self._row(oid)[0], '2026-12-18')
        self.assertEqual(self._row(oid)[2], 1)


class LoadingOrderDatePatchTests(_Base):
    def test_composite_patch_updates_date_customer_note_atomically(self):
        """复合分支：date+customer+note 一次改，单号换组重排。"""
        oid = self._order('2026-12-16', 'ACME', '旧备注')
        self._order('2026-12-17', '新客户')  # 目标组已有 1 单
        r = self.client.patch('/api/v1/loading-orders/%d' % oid, json={
            'order_note': '新备注', 'customer': '新客户', 'date': '2026-12-17'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        d = r.get_json()
        self.assertTrue(d['success'])
        self.assertEqual(d['date'], '2026-12-17')
        self.assertEqual(d['customer'], '新客户')
        self.assertEqual(d['order_num'], 2)
        self.assertEqual(d['order_note'], '新备注')
        row = self._row(oid)
        self.assertEqual((row[0], row[1], row[2], row[3]),
                         ('2026-12-17', '新客户', 2, '新备注'))

    def test_composite_patch_allows_empty_customer(self):
        """装柜客户可空：复合分支带 customer 空串仍成功，date 生效。"""
        oid = self._order('2026-12-16', 'ACME', '旧备注')
        r = self.client.patch('/api/v1/loading-orders/%d' % oid, json={
            'order_note': '新备注', 'customer': '', 'date': '2026-12-18'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        d = r.get_json()
        self.assertTrue(d['success'])
        self.assertEqual(d['customer'], '')
        self.assertEqual(d['date'], '2026-12-18')
        self.assertEqual(self._row(oid)[0], '2026-12-18')

    def test_composite_patch_empty_date_rejected(self):
        oid = self._order('2026-12-16', 'ACME')
        r = self.client.patch('/api/v1/loading-orders/%d' % oid, json={
            'order_note': 'n', 'customer': 'ACME', 'date': ''})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(r.get_json()['success'])

    def test_single_date_patch(self):
        """单 date 分支：只改日期，备注/客户不动。"""
        from models import LoadingOrder
        oid = self._order('2026-12-16', 'ACME', '保留备注')
        r = self.client.patch('/api/v1/loading-orders/%d' % oid, json={'date': '2026-12-19'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        d = r.get_json()
        self.assertTrue(d['success'])
        self.assertEqual(d['date'], '2026-12-19')
        row = self._row(oid)
        self.assertEqual(row[0], '2026-12-19')
        self.assertEqual(row[1], 'ACME')
        self.assertEqual(row[3], '保留备注')

    def test_locked_order_rejects_date_change(self):
        """锁定态：单 date 与复合分支都 403（日期进账，需红字冲销）。"""
        from models import LoadingOrder
        oid = self._order('2026-12-16', 'ACME')
        LoadingOrder.lock(oid)
        r1 = self.client.patch('/api/v1/loading-orders/%d' % oid, json={'date': '2026-12-19'})
        self.assertEqual(r1.status_code, 403)
        r2 = self.client.patch('/api/v1/loading-orders/%d' % oid, json={
            'order_note': 'n', 'customer': 'ACME', 'date': '2026-12-19'})
        self.assertEqual(r2.status_code, 403)
        self.assertEqual(self._row(oid)[0], '2026-12-16', '锁定态日期未变')

    def test_note_only_still_works_on_posted_order(self):
        """过账单只发 order_note（过账态弹框行为）：仍成功，且不动日期。"""
        oid = self._order('2026-12-16', 'ACME', '旧备注')
        r = self.client.patch('/api/v1/loading-orders/%d' % oid, json={'order_note': '只改备注'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()['success'])
        row = self._row(oid)
        self.assertEqual(row[3], '只改备注')
        self.assertEqual(row[0], '2026-12-16')


if __name__ == '__main__':
    unittest.main()
