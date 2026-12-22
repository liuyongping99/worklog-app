# -*- coding: utf-8 -*-
"""2026-11-24 强制过账提示的测试。

需求口径(用户 2026-11-24 拍板):
  · **保留「🔒 锁定」和「📥 过账」两个按钮**,不合并,不自动锁定;
  · 从生效日(按 created_at)起创建的单据,只要还没完整入账,就在页面显式提示;
  · 全部明细入账才算完成;有未解决 skipped 仍提示待过账;
  · 生效日之前创建的单据不提示,避免历史单刷红。

⚠️ 测试跑在 worklog_test.db,不碰生产库。
"""
import os
import re
import sqlite3
import sys
import uuid
from datetime import date as date_cls

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

EFFECTIVE = '2026-11-24'


def _conn():
    from models import get_db
    return get_db()


def _make_product(name, spec='', base_unit='码'):
    from models import DB_PATH
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        conn.execute('PRAGMA foreign_keys = OFF')
        conn.execute(
            'INSERT INTO product (product_code, product_name, category_id, specification, '
            'base_unit, status, created_at, updated_at) '
            "VALUES (?, ?, 1, ?, ?, 1, datetime('now','localtime'), "
            "datetime('now','localtime'))",
            (f'PR{uuid.uuid4().hex[:12]}', name, spec, base_unit))
        pid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.commit()
        return int(pid)
    finally:
        conn.close()


def _make_order(client, supplier, lines, created_at=None):
    r = client.post('/api/v1/inbound-orders',
                    json={'date': date_cls.today().isoformat(), 'supplier': supplier})
    assert r.status_code == 201, r.get_data(as_text=True)[:200]
    oid = int(r.get_json()['id'])
    for pn, sp, qty in lines:
        rr = client.post(f'/api/v1/inbound-orders/{oid}/records', json={
            'product_name': pn, 'specification': sp, 'quantity': qty, 'unit': 'y',
        })
        assert rr.status_code == 201, rr.get_data(as_text=True)[:200]
    if created_at:
        conn = _conn()
        try:
            conn.execute('UPDATE inbound_orders SET created_at = ? WHERE id = ?',
                         (created_at, oid))
            conn.commit()
        finally:
            conn.close()
    return oid


@pytest.fixture
def operator(client):
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES ('强制过账测试员', '文员', 1, datetime('now','localtime'))")
        conn.commit()
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
        sess['operator_name'] = '强制过账测试员'
    return sid


def _status(client, oid):
    r = client.get(f'/api/v1/inbound-orders/{oid}/stock-status')
    assert r.status_code == 200, r.get_data(as_text=True)[:200]
    return r.get_json()


def test_status_required_by_created_at(client, operator):
    """按 created_at 判定,不看业务 date;未过账时 needs_posting=True。"""
    _make_product('强制过账状态布A', 'REQ-A')
    oid = _make_order(client, '强制过账状态A', [('强制过账状态布A', 'REQ-A', '3')])
    st = _status(client, oid)
    assert st['posting_required'] is True
    assert st['is_complete'] is False
    assert st['needs_posting'] is True
    # 两步流程保持:未锁定时过账按钮不可用
    assert st['can_post'] is False


def test_historical_created_at_not_required(client, operator):
    """生效日前创建的单据不提示,避免历史单刷红。"""
    _make_product('强制过账状态布B', 'REQ-B')
    oid = _make_order(client, '强制过账状态B', [('强制过账状态布B', 'REQ-B', '3')],
                      created_at='2026-11-23 23:59:59')
    st = _status(client, oid)
    assert st['posting_required'] is False
    assert st['needs_posting'] is False


def test_page_shows_prompt_but_keeps_two_buttons(client, operator):
    """页面出现红标 + 红行 + 顶部计数,但锁定/过账两个按钮都还在。"""
    _make_product('强制过账页面布', 'REQ-UI')
    oid = _make_order(client, '强制过账页面', [('强制过账页面布', 'REQ-UI', '5')])
    html = client.get('/inbound-records').get_data(as_text=True)

    assert re.search(r'date-group post-required" data-order-id="%d"' % oid, html)
    assert '从今天起待过账' in html
    block = html.split(f'data-order-id="{oid}"', 1)[-1][:6000]
    assert 'badge-required' in block
    assert '待过账' in block
    # 两步按钮不变
    assert '📥 过账' in block
    assert '🔒' in block


def test_post_still_requires_lock(client, operator):
    """生效日后仍需先锁定才能过账(撤回一步过账)。"""
    _make_product('强制过账两步布', 'REQ-TWO')
    oid = _make_order(client, '强制过账两步', [('强制过账两步布', 'REQ-TWO', '7')])

    unlocked = client.post(f'/api/v1/inbound-orders/{oid}/post')
    assert unlocked.status_code == 409
    assert '锁定' in unlocked.get_json()['error']

    locked = client.patch(f'/api/v1/inbound-orders/{oid}', json={'is_locked': True})
    assert locked.status_code == 200
    posted = client.post(f'/api/v1/inbound-orders/{oid}/post')
    assert posted.status_code == 200, posted.get_data(as_text=True)[:300]

    st = _status(client, oid)
    assert st['is_complete'] is True
    assert st['needs_posting'] is False


def test_unresolved_skip_keeps_prompt(client, operator):
    """全部入账才算完成:有缺失行整单拦截(409),仍是待过账。

    2026-12-22 口径变更:过去缺失行写 skip、其余照过账(200),
    现在整单拦截、零写入(409)。但「尚未完整入账 → 显示待过账提示」不变。
    """
    ghost = '不存在SKU_' + uuid.uuid4().hex[:8]
    oid = _make_order(client, '强制过账跳过', [(ghost, 'NO-SPEC', '2')])
    client.patch(f'/api/v1/inbound-orders/{oid}', json={'is_locked': True})
    r = client.post(f'/api/v1/inbound-orders/{oid}/post')
    # 新口径:整单拦截,不再是「跳过继续过账」
    assert r.status_code == 409, r.get_data(as_text=True)[:300]
    assert '缺失' in r.get_json()['error']

    st = _status(client, oid)
    assert st['counts']['skipped'] == 0      # 不再产生 skip 行
    assert st['counts']['posted'] == 0       # 整单零写入
    assert st['has_blocking_issues'] is True
    assert st['can_post'] is False
    assert st['is_complete'] is False
    assert st['needs_posting'] is True


# ── 2026-11-27:顶部「待过账 N 单」计数修复 ────────────────────────
# 原来这个数字是 {% if %} 包住的静态文字,过账成功后 refreshStockBadges()
# 只改单组徽章、不重算顶部 → 用户全部过账完仍挂着旧的「1 单」。
# 现在徽章常驻 DOM 且带稳定 id,由 _spRefreshNeedPostBadge() 就地重算。
def test_top_badge_has_stable_ids_when_pending(client, operator):
    """有待过账单时:徽章可见、带稳定 id、计数与 DOM 红行数一致。"""
    _make_product('顶部计数布', 'REQ-TOP')
    _make_order(client, '强制过账顶部计数', [('顶部计数布', 'REQ-TOP', '2')])
    html = client.get('/inbound-records').get_data(as_text=True)

    assert 'id="needPostBadge"' in html
    assert 'id="needPostCount"' in html
    tag = re.search(r'<span id="needPostBadge"[^>]*>', html)
    assert tag and 'display:none' not in tag.group(0)
    n = int(re.search(r'id="needPostCount">(\d+)<', html).group(1))
    assert n >= 1
    assert html.count('date-group post-required') >= n


def test_top_badge_hidden_but_present_when_zero():
    """0 单时只隐藏不删除 —— 否则之后状态回退时 JS 没法把徽章再显示出来。"""
    from pathlib import Path
    from app import create_app
    src = Path(ROOT, 'templates', 'inbound-records.html').read_text(
        encoding='utf-8').splitlines()
    set_line = next(l for l in src if '_need_post_n =' in l)
    badge_line = next(l for l in src if 'id="needPostBadge"' in l)
    tpl = create_app().jinja_env.from_string(
        set_line.strip() + '\n' + badge_line.strip())

    zero = tpl.render(groups=[])
    assert 'style="display:none"' in zero
    assert 'id="needPostCount">0<' in zero

    one = tpl.render(groups=[
        {'stock_post': {'needs_posting': True}},
        {'stock_post': {}},
    ])
    assert 'display:none' not in one
    assert 'id="needPostCount">1<' in one
