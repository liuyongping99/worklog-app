"""入库页 placement 图与主商品图分离测试(2026-09-15)。

背景:用户在 /inbound-records 点「点数」按钮添加 placement 图后,图同时出现在
主商品图区(.order-images-area)和 .placement-area,重复显示。
出货页 /shipping-records 已正确(后端过滤 source='placement'),入库页后端漏过滤。

修复:blueprints/inbound.py 在传给模板前从 group.images 排除 source='placement',
让 placement 图只走 .placement-area 平铺区,不再混到主商品图区。

防回归测试:
  1. 端到端:GET /inbound-records,parse HTML,.order-images-area 段内不应含 placement 图
  2. 端到端:.placement-area 段内应含 placement 图(数据源未丢)
  3. 普通图源 (upload/ai/copy_paper_label) 仍展示在主图区
  4. 对照:出货页 shipping.py 仍含 source='placement' 过滤(防 shipping 退化)
"""
import os
import re
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app


class InboundPlacementImageSeparationTests(unittest.TestCase):
    """入库页 placement 与主图分离 — 4 项核心覆盖。"""

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        # 测试用 session:直接设 operator_id,绕开登录页
        # 找一个 active staff id
        #
        # ⚠️ 2026-11-28 修正:原来用**相对路径** 'worklog.db' → 命中的是**生产库**,
        #    而 app 的登录闸门是拿 session 里的 id 去**应用真正在用的那个库**
        #    (pytest 下 = worklog_test.db) 里查 staff。
        #    → 两个库对不上时闸门直接 302 跳登录页,
        #      断言就变成「页面里没有 .order-images-area」这种看不懂的假红。
        #    → 统一用 models._db.DB_PATH,跟页面渲染同一个库。
        import sqlite3
        from models import _db
        conn = sqlite3.connect(_db.DB_PATH)
        cur = conn.cursor()
        cur.execute('SELECT id FROM staff WHERE is_active=1 LIMIT 1')
        row = cur.fetchone()
        conn.close()
        if row:
            with cls.client.session_transaction() as sess:
                sess['operator_id'] = row[0]

    def _has_placement_order(self):
        from models import _db
        conn = sqlite3.connect(_db.DB_PATH)
        cur = conn.cursor()
        cur.execute("""
            SELECT 1 FROM inbound_images WHERE source='placement' LIMIT 1
        """)
        row = cur.fetchone()
        conn.close()
        return row is not None

    def _placement_window(self):
        """取一张 placement 图所属入库单的日期，作为请求窗口。

        ⚠️ 2026-11-28 修正（两处）：
        ① 原来这里写的是 `?focus_date=2026-09-15`，
           但**入库页根本不认 focus_date**（`blueprints/inbound.py:inbound_records()`
           只看 `start_date` / `end_date`，没给就默认「今天-2 ~ 今天」）。
           → 请求其实落在「最近 3 天」窗口上，跟 2026-09-15 的数据毫无关系。
           → 哪天最近 3 天恰好没有带图的入库单，`.order-images-area` 段就不存在，
              正则匹配不上，测试**假红**（2026-11-28 日历翻页当天就翻出来 3 条）。
        ② 原来查库用**相对路径** `'worklog.db'` → 命中的是**生产库**，
           而页面是用 `worklog_test.db` 渲染的 —— **查的是一个库、渲染的是另一个库**，
           全量跑时两个库的数据已经漂移开了，断言必然对不上。
           → 现在统一用**应用真正在用的那个库**（`models._db.DB_PATH`）。

        查不到带 placement 图的单子就 skip（跟原 `_has_placement_order()` 的口径一致）。
        """
        from models import _db
        conn = sqlite3.connect(_db.DB_PATH)
        cur = conn.cursor()
        cur.execute("""
            SELECT o.date FROM inbound_images i
            JOIN inbound_orders o ON o.id = i.order_pk
            WHERE i.source='placement' AND o.date IS NOT NULL
            ORDER BY o.date DESC LIMIT 1
        """)
        row = cur.fetchone()
        conn.close()
        if not row:
            return None
        return row[0]

    def _get_inbound_page(self, day):
        """按**真实生效**的日期窗口取入库页 HTML。"""
        resp = self.client.get('/inbound-records?start_date=%s&end_date=%s' % (day, day))
        self.assertEqual(resp.status_code, 200)
        return resp.get_data(as_text=True)

    def test_main_image_area_excludes_placement(self):
        """核心:模板主图区(.order-images-area)不应含 inb_placement_ 图。

        修前:模板 line 724 selectattr('ne', 'ai') 漏过滤,placement 图混到主图区
        修后:后端排除 placement,主图区无 inb_placement_ 路径
        """
        day = self._placement_window()
        if not day:
            self.skipTest('worklog.db 无带 placement 图的入库单,跳过')

        html = self._get_inbound_page(day)

        # 截取 .order-images-area 段到 .placement-area 段之间的内容
        match = re.search(
            r'class="order-images-area[^"]*"[^>]*>(.*?)class="placement-area',
            html, re.DOTALL)
        self.assertIsNotNone(match, '模板结构可能改了,无法解析 .order-images-area 段')
        assert match is not None
        main_html = match.group(1)

        placement_in_main = main_html.count('inb_placement_')
        self.assertEqual(placement_in_main, 0,
            f'.order-images-area 段内不应含 inb_placement_ 图片(出现 {placement_in_main} 次)'
            f'\n\nmain_segment_start={main_html[:500]}')

    def test_placement_area_keeps_placement_images(self):
        """.placement-area 段仍正确显示 placement 图(数据未丢)。"""
        day = self._placement_window()
        if not day:
            self.skipTest('worklog.db 无带 placement 图的入库单,跳过')

        html = self._get_inbound_page(day)

        # 遍历所有 .placement-area 段,只要任意一段含 inb_placement_ 图就算通过
        all_placement_segments = re.findall(
            r'class="placement-area[^"]*"[^>]*>(.*?)(?=<form|</body)',
            html, re.DOTALL)
        has_placement_img = any(
            'inb_placement_' in seg for seg in all_placement_segments)
        self.assertTrue(has_placement_img,
            f'所有 .placement-area 段内都没 inb_placement_ 图(共 {len(all_placement_segments)} 段),'
            f'placement 数据源可能丢了')

    def test_normal_image_sources_kept_in_main_area(self):
        """主图区仍展示普通图(upload/ai/copy_paper_label)。"""
        day = self._placement_window()
        if not day:
            self.skipTest('worklog.db 无带 placement 图的入库单,跳过')

        html = self._get_inbound_page(day)

        match = re.search(
            r'class="order-images-area[^"]*"[^>]*>(.*?)class="placement-area',
            html, re.DOTALL)
        self.assertIsNotNone(match)
        assert match is not None
        main_html = match.group(1)

        # 主图区应至少含 1 张图(可能是 upload/ai/copy_paper_label)
        self.assertIn('class="img-item', main_html,
            '主图区仍应展示普通商品图')

    def test_shipping_baseline_unchanged(self):
        """对照:出货页后端仍过滤 source='placement',防 shipping 退化。"""
        with open('blueprints/shipping.py', 'r', encoding='utf-8') as f:
            content = f.read()
        # 出货页应在后端构造 non_ai 时排除 placement
        self.assertIn("'placement'", content,
            '出货页后端应过滤 source=placement(防止 shipping 退化)')
        self.assertIn("'ai'", content,
            '出货页后端应过滤 source=ai')


if __name__ == '__main__':
    unittest.main()