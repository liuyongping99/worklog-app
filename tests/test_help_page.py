# -*- coding: utf-8 -*-
"""使用手册页 (/help) 防回归测试。

背景：2026-11-30 新增「📘 使用手册」页（templates/help.html），
面向第一次用系统的人 —— 功能地图 / 操作流程 / 亮点 / FAQ / 快捷入口。

守的是什么：
1. 页面能打开（登录闸门放行后 200，不是 302 跳登录页）
2. 六个章节锚点都在（#s1~#s6）—— 少一个就说明目录跳不过去
3. 顶部统计是**实时查库**的：正常情况下不能是 '—'
   （写死快照就是 CLAUDE.md 踩坑点 §12 说的「会腐烂的状态」）
4. 导航栏和首页都有入口 —— 页面做得再好，用户找不到也等于没有
"""
import os
import sqlite3
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app


class HelpPageTests(unittest.TestCase):
    """使用手册页 —— 4 项核心覆盖。"""

    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()
        # 登录态：staff id 必须来自**应用真正在用的那个库**
        # （生产库 / 测试库对不上 → 闸门 302 → 断言全变假红）
        from models import _db
        conn = sqlite3.connect(_db.DB_PATH)
        row = conn.execute('SELECT id FROM staff WHERE is_active=1 LIMIT 1').fetchone()
        conn.close()
        if row:
            with cls.client.session_transaction() as sess:
                sess['operator_id'] = row[0]

    def _html(self):
        resp = self.client.get('/help')
        self.assertEqual(resp.status_code, 200, '使用手册页打不开')
        return resp.get_data(as_text=True)

    def test_page_renders_with_all_sections(self):
        """页面 200，且六个章节锚点齐全。"""
        html = self._html()
        for anchor in ('id="s1"', 'id="s2"', 'id="s3"',
                       'id="s4"', 'id="s5"', 'id="s6"'):
            self.assertIn(anchor, html, '缺章节锚点 %s' % anchor)

    def test_stats_are_live_not_hardcoded(self):
        """顶部统计实时查库 —— 正常时不能全是 '—'（那就是写死的假数字）。"""
        html = self._html()
        self.assertIn('class="help-stat"', html)
        # 「在册 SKU / 累计单据 / 业务图片 / 库存流水」四个胶囊
        for label in ('在册 SKU', '累计单据', '业务图片', '库存流水'):
            self.assertIn(label, html, '缺统计项 %s' % label)
        # 至少有一个真实数字（'—' 是取不到时的占位）
        self.assertNotIn('<div class="v">—</div><div class="k">在册 SKU',
                         html, 'SKU 统计取不到，检查 _help_stats()')

    def test_key_links_present(self):
        """核心功能入口都在手册里（少一个就是漏讲）。"""
        html = self._html()
        for href in ('/shipping-records', '/inbound-records', '/loading-orders',
                     '/stock', '/stock-count', '/tools/point-count/',
                     '/m/', '/unified-search', '/products'):
            self.assertIn('href="%s"' % href, html, '手册里缺入口 %s' % href)

    def test_nav_and_homepage_have_entry(self):
        """导航栏 + 首页都有「使用手册」入口。"""
        base = self.client.get('/').get_data(as_text=True)
        self.assertIn('href="/help"', base, '首页没有使用手册入口')
        # 导航栏（base.html）里也应有
        with open(os.path.join(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))), 'templates', 'base.html'),
                encoding='utf-8') as f:
            nav = f.read()
        self.assertIn('href="/help"', nav, '导航栏没有使用手册入口')


if __name__ == '__main__':
    unittest.main()
