# -*- coding: utf-8 -*-
"""综合查找「盘点差额=0 的无变化行」测试。

背景：盘点提交时只有 |delta|>TOL 才写 adjust 流水，差额=0 的行没有流水，
从 stock_ledger 查不到。UnifiedSearch 从 stock_count_items 只读补出这些行，
bill_type='count-nochange'、posting_status='nochange'、quantity=0、
raw_quantity=实盘数，与三类订单 + 有流水的盘点行一起按日期汇总。

验证：
- 补出的行字段语义正确（数量=实盘、差额=0、状态=nochange、挂到盘点单）
- 只补已提交(status=closed)、有实盘数的行
- 已有流水的不重复补（NOT EXISTS 精确排除）
- 商品名/规格/日期过滤对无变化行同样生效
- 换算支数按实盘原始数算
- 只读：搜索前后库内容不变
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models.orders import UnifiedSearch


class TestNoChangeRows:
    def test_nochange_rows_exist_and_shape(self):
        """全库能补出无变化行，字段语义正确。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2000-01-01', end_date='2099-12-31')
        nc = [r for r in rows if r.get('bill_type') == 'count-nochange']
        assert nc, '应有差额=0的盘点行被补出'
        for r in nc:
            assert r['type'] == 'adjust'
            assert r['quantity'] == 0, '无变化行差额恒为0'
            assert r['raw_quantity'] is not None, '无变化行应带实盘原始数'
            assert r['posting_status'] == 'nochange'
            assert r['bill_label'].startswith('盘点单 #')
            assert r['bill_link'].startswith('/stock-count/')
            assert '未生成流水' in r['remark']

    def test_nochange_not_duplicated_with_ledger_rows(self):
        """同一 (盘点单, 商品) 不会既在流水行又在无变化行出现。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2000-01-01', end_date='2099-12-31')
        keys = [(r.get('bill_label'), r.get('product_name'), r.get('specification'),
                 r.get('raw_quantity'))
                for r in rows if r.get('bill_type') in ('count', 'count-nochange')]
        # 无变化行 quantity=0，流水行理论上也可能 raw=差额（新建即盘平）——
        # 用 (单号,品名,规格,实盘数) 做键，重复即视为补重了
        assert len(keys) == len(set(keys)), '同一盘点行不应既出现在流水又出现在无变化行'

    def test_date_filter_applies(self):
        """日期过滤对无变化行同样生效。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2026-12-18', end_date='2026-12-18')
        nc = [r for r in rows if r.get('bill_type') == 'count-nochange']
        assert nc, '12-18 应有无变化行'
        assert all(r['date'] == '2026-12-18' for r in nc)

        none = UnifiedSearch.search(
            scope=['adjust'], start_date='1999-01-01', end_date='1999-12-31')
        assert not [r for r in none if r.get('bill_type') == 'count-nochange']

    def test_product_filter_applies(self):
        """商品名过滤对无变化行同样生效。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2000-01-01', end_date='2099-12-31',
            product_name='利达纹')
        nc = [r for r in rows if r.get('bill_type') == 'count-nochange']
        assert nc
        assert all('利达纹' in (r.get('product_name') or '') for r in nc)

    def test_pieces_hint_uses_raw_quantity(self):
        """无变化行换算支数按实盘原始数算（2850÷30=95支）。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2026-12-18', end_date='2026-12-18')
        hit = [r for r in rows
               if r.get('bill_type') == 'count-nochange'
               and r.get('product_name') == '露华里'
               and r.get('specification') == '足0.8白色']
        assert hit, '12-18 应有露华里足0.8白色的无变化行'
        assert hit[0]['raw_quantity'] == 2850
        assert hit[0]['pieces_hint'] == '95支'

    def test_only_reversed_excludes_nochange(self):
        """仅看已冲销时不含无变化行（它们没有流水/状态）。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2000-01-01', end_date='2099-12-31',
            only_reversed=True)
        assert not [r for r in rows if r.get('bill_type') == 'count-nochange']

    def test_search_is_readonly(self):
        """补出无变化行纯只读：搜索前后库内容不变。"""
        import sqlite3
        from models import get_db

        conn = get_db()
        before = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        before_rows = {
            t: conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            for t in ('stock_ledger', 'stock_count_items', 'stock_counts', 'product')
        }
        UnifiedSearch.search(scope=['adjust'],
                             start_date='2000-01-01', end_date='2099-12-31')
        after = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        after_rows = {
            t: conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            for t in before_rows
        }
        conn.close()
        assert before == after
        assert before_rows == after_rows
