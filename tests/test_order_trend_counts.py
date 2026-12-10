# -*- coding: utf-8 -*-
"""订单趋势聚合测试：最近 7 天（按日）+ 最近 6 个月（按月）。

覆盖 2026-09-29（出货页）/ 2026-10-19（入库页）新增、此前零测试的四个方法：
    ShippingOrder.count_by_date_range / count_by_month_range
    InboundOrder .count_by_date_range / count_by_month_range

锁住的契约（见方法 docstring）：
  1. date_range 闭区间，长度 == 区间天数，按日期升序，0 单日期占位
  2. month_range 闭区间，长度 == 区间月数，按月份升序，跨年正确，0 单月份占位
  3. 两个页面把 trend_daily / trend_monthly 渲染成
     id="trendDaily"/"trendMonthly" 的 data-points JSON（7 点 / 6 点）
  4. 出货/入库互不串表（同一天两边各建单，趋势只数自己那张表）

每个用例自建临时库，不依赖生产库。
"""
import html as _html
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import date as _date, timedelta as _td

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import models._db as _db


class _TrendBase(unittest.TestCase):
    """每用例一套干净的临时库。"""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.tmp.close()
        self._orig = _db.DB_PATH
        _db.DB_PATH = self.tmp.name
        from models import init_db
        init_db()

    def tearDown(self):
        _db.DB_PATH = self._orig
        for ext in ('', '-wal', '-shm'):
            p = self.tmp.name + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass


class ShippingDailyRangeTests(_TrendBase):
    def test_zero_days_are_filled_and_sorted(self):
        from models.orders import ShippingOrder
        ShippingOrder.create('2026-11-01', '客户A')
        ShippingOrder.create('2026-11-03', '客户B')
        ShippingOrder.create('2026-11-03', '客户C')
        rows = ShippingOrder.count_by_date_range('2026-11-01', '2026-11-04')
        self.assertEqual(
            [r['date'] for r in rows],
            ['2026-11-01', '2026-11-02', '2026-11-03', '2026-11-04'])
        self.assertEqual([r['count'] for r in rows], [1, 0, 2, 0])

    def test_single_day_closed_interval(self):
        from models.orders import ShippingOrder
        ShippingOrder.create('2026-11-05', '客户A')
        rows = ShippingOrder.count_by_date_range('2026-11-05', '2026-11-05')
        self.assertEqual(rows, [{'date': '2026-11-05', 'count': 1}])

    def test_empty_range_all_zero(self):
        from models.orders import ShippingOrder
        rows = ShippingOrder.count_by_date_range('2025-01-01', '2025-01-03')
        self.assertEqual(len(rows), 3)
        self.assertEqual([r['count'] for r in rows], [0, 0, 0])


class InboundDailyRangeTests(_TrendBase):
    def test_zero_days_filled_and_counts_inbound_only(self):
        from models.orders import InboundOrder, ShippingOrder
        InboundOrder.create('2026-11-02', '供应商A')
        InboundOrder.create('2026-11-02', '供应商B')
        # 同日期的出货单不应被计入入库趋势（表名不能串）
        ShippingOrder.create('2026-11-02', '客户A')
        rows = InboundOrder.count_by_date_range('2026-11-01', '2026-11-03')
        self.assertEqual([r['count'] for r in rows], [0, 2, 0])


class ShippingMonthlyRangeTests(_TrendBase):
    def test_cross_year_fills_and_sorts(self):
        from models.orders import ShippingOrder
        ShippingOrder.create('2026-11-05', '客户A')
        ShippingOrder.create('2026-11-20', '客户B')
        ShippingOrder.create('2027-01-10', '客户C')
        rows = ShippingOrder.count_by_month_range('2026-11', '2027-02')
        self.assertEqual(
            [r['month'] for r in rows],
            ['2026-11', '2026-12', '2027-01', '2027-02'])
        self.assertEqual([r['count'] for r in rows], [2, 0, 1, 0])

    def test_single_month(self):
        from models.orders import ShippingOrder
        ShippingOrder.create('2026-12-01', '客户A')
        rows = ShippingOrder.count_by_month_range('2026-12', '2026-12')
        self.assertEqual(rows, [{'month': '2026-12', 'count': 1}])


class InboundMonthlyRangeTests(_TrendBase):
    def test_cross_year_and_inbound_only(self):
        from models.orders import InboundOrder, ShippingOrder
        InboundOrder.create('2026-11-05', '供应商A')
        InboundOrder.create('2026-12-05', '供应商B')
        ShippingOrder.create('2026-11-05', '客户A')
        rows = InboundOrder.count_by_month_range('2026-11', '2026-12')
        self.assertEqual([r['month'] for r in rows], ['2026-11', '2026-12'])
        self.assertEqual([r['count'] for r in rows], [1, 1])


def _extract_points(html_text, chart_id):
    """从渲染后的 HTML 里取指定图表的 data-points JSON。"""
    m = re.search(r'id="%s"[^>]*data-points=\'(.*?)\'' % chart_id, html_text)
    if not m:
        raise AssertionError('页面缺少 %s 的 data-points' % chart_id)
    return json.loads(_html.unescape(m.group(1)))


class TrendPanelRenderTests(_TrendBase):
    """页面必须把 trend_daily / trend_monthly 真正渲染进图表容器。"""

    def _client(self):
        """建 test client 并注入一个有效 operator（页面被全局 before_request 拦未登录）。"""
        from app import create_app
        from models.tasks_flow import StaffDB
        app = create_app()
        app.config['TESTING'] = True
        c = app.test_client()
        sid = StaffDB.create('trend_test', '调度')['id']
        with c.session_transaction() as s:
            s['operator_id'] = sid
        return c

    def test_shipping_page_renders_7_daily_and_6_monthly_points(self):
        from models.orders import ShippingOrder
        today = _date.today()
        ShippingOrder.create(today.isoformat(), '客户A')
        ShippingOrder.create(today.isoformat(), '客户B')
        ShippingOrder.create((today - _td(days=2)).isoformat(), '客户C')

        resp = self._client().get('/shipping-records')
        self.assertEqual(resp.status_code, 200)
        text = resp.get_data(as_text=True)
        daily = _extract_points(text, 'trendDaily')
        monthly = _extract_points(text, 'trendMonthly')
        self.assertEqual(len(daily), 7, '最近 7 天应为 7 个点')
        self.assertEqual(len(monthly), 6, '最近 6 个月应为 6 个点')
        self.assertEqual(daily[-1], {'date': today.isoformat(), 'count': 2})
        self.assertEqual(daily[-3]['count'], 1, '前天应有 1 单')

    def test_inbound_page_renders_7_daily_and_6_monthly_points(self):
        from models.orders import InboundOrder
        today = _date.today()
        InboundOrder.create(today.isoformat(), '供应商A')

        resp = self._client().get('/inbound-records')
        self.assertEqual(resp.status_code, 200)
        text = resp.get_data(as_text=True)
        daily = _extract_points(text, 'trendDaily')
        monthly = _extract_points(text, 'trendMonthly')
        self.assertEqual(len(daily), 7)
        self.assertEqual(len(monthly), 6)
        self.assertEqual(daily[-1], {'date': today.isoformat(), 'count': 1})


if __name__ == '__main__':
    unittest.main()
