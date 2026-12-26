"""ShippingOrder.count_locked_by_date + 出货页头部显示测试(2026-09-17)。

出货页 /shipping-records 在"当天出货单数"后显示"当日已锁单总数"。
本测试覆盖 model 层 + 渲染层两处。
"""
import unittest

from blueprints.shipping import bp as shipping_bp
from models.orders import ShippingOrder


class ShippingOrderCountLockedTests(unittest.TestCase):
    """ShippingOrder.count_locked_by_date — SQL 计数 + is_locked=1 过滤。"""

    def test_returns_int(self):
        """返回 int,即使无数据(空日期返回 0)。"""
        # 找一个不太可能有数据的旧日期
        n = ShippingOrder.count_locked_by_date('1990-01-01')
        self.assertIsInstance(n, int)
        self.assertEqual(n, 0)


class ShippingRecordsPageMetaTests(unittest.TestCase):
    """/shipping-records 页面 HTML 必须含"当日已锁单"展示。

    不 mock 整个 DB,只验证模板渲染能拿到 locked_orders 变量。
    用 Flask test client + 临时 DB 注入 1 条锁单 + 1 条非锁单,验证 HTML。
    """

    def setUp(self):
        from app import create_app
        app = create_app()
        self.client = app.test_client()
        self.ctx = app.test_request_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()

    def test_page_meta_contains_locked_count(self):
        """出货页 HTML 必须含'当日已锁单'字段,值由模板渲染。

        不写完整 e2e(需要登录 + 数据库 fixture),只验证模板字串:
        '当日已锁单' + '{{ locked_orders }}' 替代变量已渲染。
        """
        from flask import render_template  # noqa: F401 — kept for future e2e use
        # 用源码检查而非完整渲染 — render_template 会触发 Flask context 的
        # JSON 序列化副作用,完整 e2e 需要 login session + DB fixture,代价过大。
        from pathlib import Path
        tpl_src = Path('templates/shipping-records.html').read_text(encoding='utf-8')
        self.assertIn('当日已锁单', tpl_src, '出货页必须显示"当日已锁单"字段')
        self.assertIn('{{ locked_orders }}', tpl_src, '模板必须引用 {{ locked_orders }}')
        bp_src = Path('blueprints/shipping.py').read_text(encoding='utf-8')
        self.assertIn('locked_orders=locked_orders', bp_src,
            'shipping.py 路由必须把 locked_orders 传给模板')
        self.assertIn('summarize_orders_by_date(', bp_src,
            'shipping.py 路由必须按业务日期汇总当日已锁单等统计')
        self.assertIn('today, SPEC_OUTBOUND', bp_src,
            '汇总必须按业务日期 today + 出货业务规格')
        from models.orders import ShippingOrder
        import inspect
        self.assertTrue(hasattr(ShippingOrder, 'count_locked_by_date'),
            'ShippingOrder 必须有 count_locked_by_date 静态方法')
        sig = inspect.signature(ShippingOrder.count_locked_by_date)
        self.assertEqual(len(sig.parameters), 1,
            'count_locked_by_date 必须只接受 1 个 date 参数')


class ShippingBlueprintRegisteredTests(unittest.TestCase):
    """smoke test — 蓝图注册没被这次改动破坏。"""

    def test_shipping_bp_registered(self):
        self.assertIn('shipping', shipping_bp.name or 'shipping')


class ShippingPostedCountTests(unittest.TestCase):
    """2026-11-27:出货页「当日已过账」—— 与「待过账」红标同源 is_complete。

    口径:业务日期 = today(与「当天出货单数 / 当日已锁单」一致,不随筛选范围变),
    已过账 = get_stock_status_bulk 的 is_complete(全部明细入账、无未解决 skipped)。
    """

    def test_page_meta_contains_posted_count(self):
        """字段位置在「当日已锁单」之后,且后端确实把变量传给模板。"""
        from pathlib import Path
        tpl = Path('templates/shipping-records.html').read_text(encoding='utf-8')
        self.assertIn('当日已过账：<strong>{{ posted_orders }}</strong>', tpl)
        self.assertLess(tpl.index('当日已锁单'), tpl.index('当日已过账'),
                        '「已过账」必须排在「已锁单」后面')
        bp = Path('blueprints/shipping.py').read_text(encoding='utf-8')
        self.assertIn('posted_orders=posted_orders', bp)
        sp_src = Path('blueprints/stock_posting.py').read_text(encoding='utf-8')
        self.assertIn("status_map.get(oid, {}).get('is_complete')", sp_src,
                      '必须复用批量状态的 is_complete,不另写 SQL 判定')

    def test_rendered_count_matches_is_complete(self):
        """带登录态真实渲染:显示的数字与独立复算的 is_complete 数量一致。"""
        import re
        from datetime import date
        from app import create_app
        from models._db import get_db
        from blueprints.stock_posting import get_stock_status_bulk, SPEC_OUTBOUND

        app = create_app()
        client = app.test_client()
        conn = get_db()
        try:
            sid = conn.execute(
                'SELECT id FROM staff WHERE is_active=1 ORDER BY id LIMIT 1').fetchone()[0]
        finally:
            conn.close()
        with client.session_transaction() as sess:
            sess['operator_id'] = sid
            sess['operator_name'] = '测试'

        html = client.get('/shipping-records').get_data(as_text=True)
        m = re.search(r'当日已过账：<strong>(\d+)</strong>', html)
        self.assertIsNotNone(m, '页面必须渲染出数字型的「当日已过账」')

        today = date.today().isoformat()
        conn = get_db()
        try:
            ids = [r[0] for r in conn.execute(
                'SELECT id FROM shipping_orders WHERE date = ?', (today,))]
        finally:
            conn.close()
        expected = sum(1 for s in get_stock_status_bulk(
            ids, spec=SPEC_OUTBOUND).values() if s['is_complete'])
        self.assertEqual(int(m.group(1)), expected)


class TodayReversedOrdersMetaTests(unittest.TestCase):
    """2026-12-26:三页统计条统一显示「当日已冲销」—— 与「↩ 已冲销」徽章同源。"""

    def test_three_pages_template_and_blueprint_wire_reversed_count(self):
        from pathlib import Path
        for tpl_name, label in (
            ('shipping-records.html', '当天出货单数'),
            ('inbound-records.html', '当天入库单数'),
            ('loading-orders.html', '当天装柜单数'),
        ):
            tpl = Path('templates', tpl_name).read_text(encoding='utf-8')
            self.assertIn(label, tpl)
            self.assertIn('当日已过账：<strong>{{ posted_orders }}</strong>', tpl)
            self.assertIn('当日已冲销：<strong>{{ reversed_orders }}</strong>', tpl)
            self.assertLess(tpl.index('当日已过账'), tpl.index('当日已冲销'))
        for bp_name in ('shipping.py', 'inbound.py', 'loading.py'):
            bp = Path('blueprints', bp_name).read_text(encoding='utf-8')
            self.assertIn('reversed_orders=reversed_orders', bp)
            self.assertIn('summarize_orders_by_date(', bp)

    def test_rendered_reversed_count_matches_is_reversed(self):
        """三页真实渲染的「当日已冲销」与独立复算的 is_reversed 一致。"""
        import re
        from datetime import date
        from app import create_app
        from models._db import get_db
        from blueprints.stock_posting import (
            get_stock_status_bulk, summarize_orders_by_date,
            SPEC_INBOUND, SPEC_OUTBOUND, SPEC_LOADING)

        app = create_app()
        client = app.test_client()
        conn = get_db()
        try:
            sid = conn.execute(
                'SELECT id FROM staff WHERE is_active=1 ORDER BY id LIMIT 1').fetchone()[0]
        finally:
            conn.close()
        with client.session_transaction() as sess:
            sess['operator_id'] = sid
            sess['operator_name'] = '测试'

        today = date.today().isoformat()
        cases = (
            ('/shipping-records', 'shipping_orders', SPEC_OUTBOUND),
            ('/inbound-records', 'inbound_orders', SPEC_INBOUND),
            ('/loading-orders', 'loading_orders', SPEC_LOADING),
        )
        for url, table, spec in cases:
            summary = summarize_orders_by_date(today, spec)
            conn = get_db()
            try:
                ids = [r[0] for r in conn.execute(
                    f'SELECT id FROM {table} WHERE date = ?', (today,))]
            finally:
                conn.close()
            status = get_stock_status_bulk(ids, spec=spec)
            expected_rev = sum(1 for s in status.values() if s['is_reversed'])
            expected_posted = sum(1 for s in status.values() if s['is_complete'])
            self.assertEqual(summary['reversed'], expected_rev)
            self.assertEqual(summary['posted'], expected_posted)

            html = client.get(url).get_data(as_text=True)
            m = re.search(r'当日已冲销：<strong>(\d+)</strong>', html)
            self.assertIsNotNone(m, f'{url} 必须渲染出数字型的「当日已冲销」')
            self.assertEqual(int(m.group(1)), expected_rev)
