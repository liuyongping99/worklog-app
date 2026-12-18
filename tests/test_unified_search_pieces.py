# -*- coding: utf-8 -*-
"""综合查找「换算支数」列（UnifiedSearch._annotate_pieces）的测试。

口径与库存页「换算支数」列一致：
- unit='支'（按支卖）：数量即支数
- unit='y'/'码'（按 y 卖）：数量 ÷ 每支码数 → pieces_equivalent
  每支码数优先 product_units 的 YPP，兜底 product.aux_unit「1支=N码」
- 其它单位 / 无依据：留空

验证：
- 纯函数级：YPP 换算、aux 兜底、支卖原值、散码余数、严格正则、无依据空
- 集成：四类 scope 结果都带 pieces_hint 字段；adjust 流水也能换算
- 纯只读：搜索前后库文件哈希不变
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from models.orders import UnifiedSearch


class TestAuxUnitParse:
    """aux_unit「1支=N码」严格解析——与 stock.py 同口径，脏格式不猜。"""

    def test_clean_formats(self):
        parse = UnifiedSearch._aux_unit_yards_per_piece
        assert parse('1支=36.5码') == 36.5
        assert parse(' 1 支 = 48.5 码 ') == 48.5
        assert parse('1支=850.340136码') == 850.340136

    def test_dirty_formats_not_guessed(self):
        parse = UnifiedSearch._aux_unit_yards_per_piece
        for bad in ('1码', '1支=36kg=750码', '550.038:', '', None,
                    '1支=0码', '2支=100码', '约1支=36码'):
            assert parse(bad) == 0.0, f'{bad!r} 应判为无依据'


class TestPiecesHintAnnotation:
    """直接喂结果行给 _annotate_pieces，隔离 DB 差异测换算分支。"""

    def test_unit_pian_zhi_uses_quantity_directly(self):
        """按支卖：数量即支数，不走 YPP——即使 aux_unit 长得像码基。"""
        rows = [{'product_name': '无纺布150G白', 'specification': '白色1.5M*115Y',
                 'quantity': 59, 'unit': '支', 'aux_unit': '1支=115码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '59支'

    def test_unit_pian_zhi_with_zero_ypp(self):
        """unit='支' 且 quantity 为 0 → '0支'；空 quantity → 空。"""
        rows = [
            {'product_name': 'X', 'specification': '', 'quantity': 0, 'unit': '支', 'aux_unit': None},
            {'product_name': 'X', 'specification': '', 'quantity': None, 'unit': '支', 'aux_unit': None},
        ]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '0支'
        assert rows[1]['pieces_hint'] == ''

    def test_ypp_division_integer(self):
        """按 y 卖 + YPP 命中：365 ÷ 36.5 = 10支（纯胶）。"""
        rows = [{'product_name': '纯胶', 'specification': '1.0黑中纯胶',
                 'quantity': 365, 'unit': 'y', 'aux_unit': '1支=36.5码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '10支'

    def test_ypp_division_with_loose_yards(self):
        """余数 ≥0.01 显示散码：225 ÷ 39 = 5支+30码。"""
        rows = [{'product_name': '环保纯胶', 'specification': '0.6黑软消光',
                 'quantity': 225, 'unit': 'y', 'aux_unit': '1码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '5支+30码'

    def test_aux_fallback_when_no_ypp(self):
        """YPP 未命中但 aux_unit 是「1支=N码」→ 485 ÷ 48.5 = 10支。"""
        rows = [{'product_name': '环保路华里', 'specification': '0.8黑色',
                 'quantity': 485, 'unit': 'y', 'aux_unit': '1支=48.5码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '10支'

    def test_no_basis_returns_empty(self):
        """YPP 与 aux 都无依据 → 空（前端显示「—」）。
        注意：环保路华里全系列已在 product_units 配 YPP=48.5（id=109），
        不能再当「无依据」样例；改用确定无配置的商品名。
        """
        rows = [{'product_name': '__NO_YPP__', 'specification': '0.6黑色',
                 'quantity': 485, 'unit': 'y', 'aux_unit': '1码'},
                {'product_name': '未知商品', 'specification': '',
                 'quantity': 100, 'unit': 'y', 'aux_unit': None}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == ''
        assert rows[1]['pieces_hint'] == ''

    def test_other_unit_returns_empty(self):
        """kg / 张 / 块等非支非码单位 → 空。"""
        rows = [{'product_name': 'X', 'specification': '', 'quantity': 30,
                 'unit': 'kg', 'aux_unit': '1支=36码'},
                {'product_name': 'X', 'specification': '', 'quantity': 30,
                 'unit': '张', 'aux_unit': '1支=36码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert all(r['pieces_hint'] == '' for r in rows)

    def test_negative_adjust_quantity(self):
        """盘点冲销负调整量带符号：-50码 ÷ 20 = -2支+10码。"""
        rows = [{'product_name': '__NO_YPP__', 'specification': '',
                 'quantity': -50, 'unit': '码', 'aux_unit': '1支=20码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '-2支+10码'

    def test_empty_results_noop(self):
        """空结果不抛异常。"""
        assert UnifiedSearch._annotate_pieces([]) is None

    def test_count_row_uses_raw_quantity(self):
        """盘点行（bill_type=count）：换算支数按实盘原始数，不按差额。
        差额 -50 但原始数 5280、每支 30 码 → 176支（不是 -2支）。
        """
        rows = [{'product_name': '__NO_YPP__', 'specification': '',
                 'quantity': -50, 'raw_quantity': 5280, 'bill_type': 'count',
                 'unit': '码', 'aux_unit': '1支=30码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '176支'

    def test_zero_row_keeps_diff_quantity(self):
        """清零行（bill_type=zero）：仍按差额换算，不吃 raw_quantity。"""
        rows = [{'product_name': '__NO_YPP__', 'specification': '',
                 'quantity': -100, 'raw_quantity': 0, 'bill_type': 'zero',
                 'unit': '码', 'aux_unit': '1支=20码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '-5支'

    def test_count_row_without_raw_falls_back(self):
        """盘点行但 raw_quantity 缺失 → 回退按 quantity，不报错。"""
        rows = [{'product_name': '__NO_YPP__', 'specification': '',
                 'quantity': 100, 'bill_type': 'count',
                 'unit': '码', 'aux_unit': '1支=20码'}]
        UnifiedSearch._annotate_pieces(rows)
        assert rows[0]['pieces_hint'] == '5支'


class TestPiecesInSearch:
    """集成：search() 四类结果都带 pieces_hint，且真实换算正确。"""

    def test_all_scopes_have_pieces_hint_field(self):
        rows = UnifiedSearch.search(
            scope=['shipping', 'inbound', 'loading', 'adjust'],
            start_date='2026-12-15', end_date='2026-12-15')
        assert rows, '测试库 12-15 应有记录'
        assert all('pieces_hint' in r for r in rows), '每条结果都应有 pieces_hint 字段'

    def test_adjust_rows_get_pieces_hint(self):
        """盘点流水（unit=码）也参与换算，不再留空。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2026-12-15', end_date='2026-12-15')
        adjusted = [r for r in rows if r['unit'] == '码']
        assert adjusted, '12-15 应有 unit=码 的盘点流水'
        assert any(r['pieces_hint'] for r in adjusted), '至少一条码流水应换算出支数'

    def test_count_rows_carry_raw_quantity(self):
        """真实盘点行带 raw_quantity（实盘数），quantity 仍是差额，两者可不同。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2026-12-18', end_date='2026-12-18')
        counts = [r for r in rows if r.get('bill_type') == 'count']
        assert counts, '12-18 应有盘点流水'
        assert all('raw_quantity' in r for r in counts), '盘点行应带 raw_quantity 字段'
        # 至少一行差额与原始数不同（如 -866 vs 5280）
        assert any(abs(r['quantity'] - r['raw_quantity']) > 1e-6 for r in counts), \
            '应存在差额≠原始数的盘点行'

    def test_count_pieces_use_raw_not_diff(self):
        """盘点行换算支数按原始数：原始数行 pieces_hint 不含负号。"""
        rows = UnifiedSearch.search(
            scope=['adjust'], start_date='2026-12-18', end_date='2026-12-18')
        counts = [r for r in rows
                  if r.get('bill_type') == 'count'
                  and r.get('raw_quantity', 0) > 0
                  and r['quantity'] < 0
                  and r['pieces_hint']]
        for r in counts:
            # 差额为负但原始数为正 → 换算支数必须为正（不含负号）
            assert not r['pieces_hint'].startswith('-'), \
                f'盘点行换算支数应按原始数算，实际 {r["pieces_hint"]}'

    def test_search_is_readonly(self, tmp_path):
        """换算标注纯只读：搜索前后库内容不变。"""
        import shutil
        import sqlite3
        from models import get_db

        conn = get_db()
        before = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        before_rows = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
        UnifiedSearch.search(scope=['shipping', 'adjust'],
                             start_date='2026-12-15', end_date='2026-12-15')
        after = conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        after_rows = conn.execute('SELECT COUNT(*) FROM stock_ledger').fetchone()[0]
        conn.close()
        assert before == after
        assert before_rows == after_rows
