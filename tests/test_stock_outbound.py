# -*- coding: utf-8 -*-
"""阶段 9 · 出货 / 装柜扣减库存的测试。

覆盖开发计划 `2026-11-21-库存管理-阶段9-出货装柜扣减.md` §四 · 9.8 的**九组**:

  1. 服务层参数化后**入库行为零变化**(回归对照的硬要求)
  2. 出货扣减(正负号 / 幂等 / 行级粒度 / occurred_at / 未启用不启用)
  3. 装柜扣减(同构 + `loading:` 前缀与 `outbound:` **不撞号**)
  4. 红字冲销(余额回退 / is_reversal / 再扣减被幂等挡 / 重复冲销 409)
  5. ⭐ A6 解锁守卫(过账后解锁 403,冲销后解锁 200 —— 出货 + 装柜各一组)
  6. 库存变负(允许 + 库存页标红 + 归零页标红 + CSV 同值)
  7. 盘点基准算法对**负向流水**兼容(A5 期间切分)
  8. ⭐ D1 余额可见(stock-status 带 balance / planned_qty / balance_after)
  9. 静态扫描(两页无原生弹框 / 折算逻辑只有一份 / 三页共用同一个弹框)

⚠️ 测试跑在 worklog_test.db(conftest 从生产库复制一份),不碰生产数据。
⚠️ 排查失败必须**串行**跑 pytest —— 并发跑会抢同一个 worklog_test.db。
"""
import os
import re
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TOL = 1e-6
BIZ_OUT = 'outbound'
BIZ_LOAD = 'loading'


# ── 工具 ──────────────────────────────────────────────────────────
def _conn():
    from models import get_db
    return get_db()


def _make_product(name, spec='', base_unit='码', aux_unit=None):
    """建一个 product 行,返回 product_id。

    ⚠️ 关掉外键检查:category_id=1 在测试库里未必存在,
       而阶段 8 的 R14 修复后 product 表**只**剩 category_id 一条外键。
       测试只在自己的副本库里造数据,关 FK 不影响生产。
    """
    from models import DB_PATH
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys = OFF')
        conn.execute(
            'INSERT INTO product (product_code, product_name, category_id, specification, '
            'base_unit, aux_unit, status, created_at, updated_at) '
            "VALUES (?, ?, 1, ?, ?, ?, 1, datetime('now','localtime'), "
            "datetime('now','localtime'))",
            (f'T9{abs(hash((name, spec))) % 10 ** 9}', name, spec, base_unit, aux_unit))
        pid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.commit()
        return int(pid)
    finally:
        conn.close()


def _make_shipping_order(date_str, customer, lines, locked=True, warehouse_id=1):
    """建出货单 + 明细行。lines = [(品名, 规格, 数量, 单位), ...]"""
    conn = _conn()
    try:
        conn.execute(
            'INSERT INTO shipping_orders (date, customer, order_num, created_at, is_locked, '
            'img_cols, order_note, doc_number, warehouse_id) '
            "VALUES (?, ?, 1, datetime('now','localtime'), ?, 1, '', '', ?)",
            (date_str, customer, 1 if locked else 0, warehouse_id))
        oid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        rids = []
        for i, (name, spec, qty, unit) in enumerate(lines, start=1):
            conn.execute(
                'INSERT INTO shipping_records (order_pk, product_name, specification, '
                'quantity, unit, remark, created_at, sort_order) '
                "VALUES (?, ?, ?, ?, ?, '', datetime('now','localtime'), ?)",
                (oid, name, spec, str(qty), unit, i))
            rids.append(int(conn.execute('SELECT last_insert_rowid()').fetchone()[0]))
        conn.commit()
        return oid, rids
    finally:
        conn.close()


def _make_loading_order(date_str, customer, lines, locked=True, warehouse_id=1):
    """建装柜单 + 明细行。lines = [(品名, 规格, 数量, 单位), ...]"""
    conn = _conn()
    try:
        conn.execute(
            'INSERT INTO loading_orders (date, customer, order_num, created_at, is_locked, '
            'img_cols, order_note, doc_number, warehouse_id) '
            "VALUES (?, ?, 1, datetime('now','localtime'), ?, 1, '', '', ?)",
            (date_str, customer, 1 if locked else 0, warehouse_id))
        oid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        rids = []
        for i, (name, spec, qty, unit) in enumerate(lines, start=1):
            conn.execute(
                'INSERT INTO loading_order_records (order_pk, product_name, specification, '
                'quantity, unit, remark, created_at, sort_order) '
                "VALUES (?, ?, ?, ?, ?, '', datetime('now','localtime'), ?)",
                (oid, name, spec, str(qty), unit, i))
            rids.append(int(conn.execute('SELECT last_insert_rowid()').fetchone()[0]))
        conn.commit()
        return oid, rids
    finally:
        conn.close()


def _ledger(biz_type, order_id):
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT * FROM stock_ledger WHERE biz_type = ? AND order_pk = ? ORDER BY id ASC',
            (biz_type, int(order_id))).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _stock_qty(product_id, warehouse_id=1):
    conn = _conn()
    try:
        row = conn.execute(
            'SELECT quantity, is_tracking FROM product_stock '
            'WHERE warehouse_id = ? AND product_id = ?',
            (warehouse_id, int(product_id))).fetchone()
        if not row:
            return None, None
        return float(row['quantity']), int(row['is_tracking'])
    finally:
        conn.close()


_ADJUST_SEQ = [0]


def _enable_tracking(product_id, quantity, warehouse_id=1, occurred_at='2026-11-01'):
    """把某个 SKU 置为「已启用」并给一个起始余额(模拟盘点建基线)。

    ⚠️⚠️ **必须同时写 stock_ledger,不能只写 product_stock 缓存**:
       `tests/test_stock_posting.py::_assert_a1_consistent()` 是**全库级**断言
       (扫整张 product_stock × stock_ledger,校验「缓存 == 流水重算」),
       本文件造的数据不满足它 → **不相干的文件会挂**
       (2026-11-21 实测:挂的是 test_stock_posting.py::test_criterion9_...,
        根因就在本函数只 add_quantity 没写流水 —— 踩坑点 36 同款)。

       写法照抄既有 `test_stock_posting.py::_write_adjust` 的口径:
       写一条 biz_type='adjust' 的流水,occurred_at 非空,
       balance_after = 本笔之前的余额 + 本笔数量(保证逐笔链连续)。
    """
    from models.inventory import ProductStock, StockLedger
    conn = _conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        cur = ProductStock.get(warehouse_id, product_id, conn=conn)
        base = float(cur['quantity']) if cur else 0.0
        ProductStock.ensure(warehouse_id, product_id, conn=conn)
        _ADJUST_SEQ[0] += 1
        row = conn.execute('SELECT base_unit FROM product WHERE product_id = ?',
                           (product_id,)).fetchone()
        unit = (row['base_unit'] if row and row['base_unit'] else '码')
        StockLedger.create(warehouse_id, 'adjust', f'adjust:{_ADJUST_SEQ[0]}',
                           product_id, quantity, unit,
                           occurred_at=occurred_at, balance_after=base + quantity,
                           conn=conn)
        ProductStock.add_quantity(warehouse_id, product_id, quantity, conn=conn)
        ProductStock.set_tracking(warehouse_id, product_id, 1, conn=conn)
        conn.execute('COMMIT')
    except Exception:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


@pytest.fixture
def operator(client):
    """造一个文员并给 client 挂上登录态(改账类 API 需要 current_operator)。"""
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES ('阶段9测试员', '文员', 1, datetime('now','localtime'))")
        conn.commit()
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
    return sid


# ══ 组 1 · 服务层参数化后入库行为零变化 ═══════════════════════════
def test_group1_spec_registry_and_signs():
    """PostingSpec 注册表:入库 +1 / 出货 -1 / 装柜 -1;未知类型直接报错。"""
    from blueprints.stock_posting import (SPEC_INBOUND, SPEC_LOADING,
                                          SPEC_OUTBOUND, SPECS, get_spec,
                                          PostingError)
    assert SPEC_INBOUND.sign == +1
    assert SPEC_OUTBOUND.sign == -1
    assert SPEC_LOADING.sign == -1
    assert set(SPECS) == {'inbound', 'outbound', 'loading'}
    assert get_spec('inbound') is SPEC_INBOUND
    assert get_spec('outbound') is SPEC_OUTBOUND
    assert get_spec('loading') is SPEC_LOADING
    # 表名写死在 spec 里,不接受外部传参
    assert SPEC_OUTBOUND.order_table == 'shipping_orders'
    assert SPEC_OUTBOUND.record_table == 'shipping_records'
    assert SPEC_LOADING.order_table == 'loading_orders'
    assert SPEC_LOADING.record_table == 'loading_order_records'
    # 未知类型不猜、不兜底
    with pytest.raises(PostingError):
        get_spec('nope')
    with pytest.raises(PostingError):
        get_spec('')


def test_group1_uniq_key_prefixes_do_not_collide():
    """幂等键前缀带 biz_type → 出货 #42 与装柜 #42 不撞。"""
    from blueprints.stock_posting import _uniq_key, SPEC_INBOUND, SPEC_LOADING, SPEC_OUTBOUND
    assert _uniq_key(SPEC_INBOUND, 42) == 'inbound:42'
    assert _uniq_key(SPEC_OUTBOUND, 42) == 'outbound:42'
    assert _uniq_key(SPEC_LOADING, 42) == 'loading:42'
    assert len({_uniq_key(SPEC_OUTBOUND, 42), _uniq_key(SPEC_LOADING, 42)}) == 2


def test_group1_inbound_path_unchanged_after_refactor():
    """⭐ 入库路径行为零变化:post_inbound_order ≡ post_order(SPEC_INBOUND, ...)。

    同一条明细,两条路径各跑一次(不同单),余额增量必须完全一致。
    """
    from blueprints.stock_posting import post_inbound_order, post_order, SPEC_INBOUND
    name = '阶段9入库零变化布'
    pid = _make_product(name, 'A1', base_unit='码')
    _enable_tracking(pid, 100.0)

    conn = _conn()
    try:
        conn.execute(
            'INSERT INTO inbound_orders (date, supplier, order_num, created_at, is_locked, '
            'warehouse_id) VALUES (?, ?, 1, datetime(\'now\',\'localtime\'), 1, 1)',
            ('2026-11-10', '阶段9零变化供应商'))
        o_a = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        conn.execute(
            'INSERT INTO inbound_records (order_pk, product_name, specification, quantity, '
            "unit, remark, created_at, sort_order) VALUES (?, ?, ?, ?, ?, '', "
            "datetime('now','localtime'), 1)",
            (o_a, name, 'A1', '10', 'y'))
        conn.execute(
            'INSERT INTO inbound_orders (date, supplier, order_num, created_at, is_locked, '
            'warehouse_id) VALUES (?, ?, 1, datetime(\'now\',\'localtime\'), 1, 1)',
            ('2026-11-10', '阶段9零变化供应商2'))
        o_b = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        conn.execute(
            'INSERT INTO inbound_records (order_pk, product_name, specification, quantity, '
            "unit, remark, created_at, sort_order) VALUES (?, ?, ?, ?, ?, '', "
            "datetime('now','localtime'), 1)",
            (o_b, name, 'A1', '10', 'y'))
        conn.commit()
    finally:
        conn.close()

    r1 = post_inbound_order(o_a, operator_id=1, operator_name='包装')
    r2 = post_order(SPEC_INBOUND, o_b, operator_id=1, operator_name='包装')

    assert r1['posted_count'] == r2['posted_count'] == 1
    assert abs(r1['posted_qty'] - r2['posted_qty']) < TOL
    assert r1['posted'][0]['quantity'] == r2['posted'][0]['quantity'] > 0
    assert r1['posted'][0]['unit'] == r2['posted'][0]['unit']
    assert r1['occurred_at'] == r2['occurred_at'] == '2026-11-10'
    # 文案口径也不变
    from blueprints.stock_posting import post_message, SPEC_INBOUND as SI
    assert '已入账' in post_message(SI, r1)
    assert '已入账' in post_message(SI, r2)


# ══ 组 2 · 出货扣减 ═══════════════════════════════════════════════
def test_group2_shipping_post_decreases_stock():
    """出货扣减:流水 quantity 为负、内部累计减少、occurred_at = 订单日期。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    name = '阶段9出货扣减布'
    pid = _make_product(name, 'B1', base_unit='码')
    _enable_tracking(pid, 500.0)

    oid, rids = _make_shipping_order('2026-11-11', '阶段9客户',
                                      [(name, 'B1', '30', 'y')])
    r = post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert r['posted_count'] == 1
    assert r['posted'][0]['quantity'] == -30.0
    assert r['occurred_at'] == '2026-11-11'

    led = _ledger(BIZ_OUT, oid)
    assert len(led) == 1
    assert led[0]['quantity'] == -30.0
    assert led[0]['uniq_key'] == f'outbound:{rids[0]}'
    assert led[0]['occurred_at'] == '2026-11-11'
    assert abs(led[0]['balance_after'] - 470.0) < TOL
    # raw_quantity 保留原值(正),流水数量带符号
    assert led[0]['raw_quantity'] == 30.0

    qty, tracking = _stock_qty(pid)
    assert abs(qty - 470.0) < TOL
    assert tracking == 1


def test_group2_shipping_post_is_idempotent():
    """重复点扣减 → 幂等(流水仍 1 条,余额不变)。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    name = '阶段9出货幂等布'
    pid = _make_product(name, 'B2', base_unit='码')
    _enable_tracking(pid, 500.0)
    oid, _ = _make_shipping_order('2026-11-11', '阶段9幂等客户',
                                  [(name, 'B2', '40', 'y')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    r2 = post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert len(_ledger(BIZ_OUT, oid)) == 1
    assert r2['already_posted'] is True
    assert r2['posted_count'] == 0
    qty, _ = _stock_qty(pid)
    assert abs(qty - 460.0) < TOL


def test_group2_shipping_post_requires_lock():
    """没锁定的单不能扣减(闸门①)。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND, PostingError
    name = '阶段9未锁布'
    _make_product(name, 'B3', base_unit='码')
    oid, _ = _make_shipping_order('2026-11-11', '阶段9未锁客户',
                                  [(name, 'B3', '5', 'y')], locked=False)
    with pytest.raises(PostingError) as e:
        post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert e.value.status == 409


def test_group2_untracked_product_stays_untracked():
    """未启用商品:流水照记,但 is_tracking 仍 0(不自动启用)。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    name = '阶段9未启用布'
    pid = _make_product(name, 'B4', base_unit='码')
    oid, _ = _make_shipping_order('2026-11-11', '阶段9未启用客户',
                                  [(name, 'B4', '12', 'y')])
    r = post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert r['posted_count'] == 1
    assert len(r['not_tracking']) == 1
    qty, tracking = _stock_qty(pid)
    assert tracking == 0          # 没启用
    assert abs(qty - (-12.0)) < TOL   # 内部累计照记(负)


# ══ 组 3 · 装柜扣减 ═══════════════════════════════════════════════
def test_group3_loading_post_decreases_stock():
    """装柜扣减:同构,流水 quantity 为负,幂等键前缀 loading:。"""
    from blueprints.stock_posting import post_order, SPEC_LOADING
    name = '阶段9装柜扣减布'
    pid = _make_product(name, 'C1', base_unit='码')
    _enable_tracking(pid, 200.0)
    oid, rids = _make_loading_order('2026-11-12', '阶段9装柜客户',
                                    [(name, 'C1', '25', 'y')])
    r = post_order(SPEC_LOADING, oid, operator_id=1, operator_name='测试')
    assert r['posted_count'] == 1
    assert r['posted'][0]['quantity'] == -25.0
    led = _ledger(BIZ_LOAD, oid)
    assert len(led) == 1
    assert led[0]['uniq_key'] == f'loading:{rids[0]}'
    qty, _ = _stock_qty(pid)
    assert abs(qty - 175.0) < TOL


def test_group3_outbound_and_loading_same_record_id_do_not_collide():
    """⭐ 出货 #42 与装柜 #42 各扣各的(幂等键前缀不同)。"""
    from blueprints.stock_posting import post_order, SPEC_LOADING, SPEC_OUTBOUND
    name = '阶段9双扣布'
    pid = _make_product(name, 'C2', base_unit='码')
    _enable_tracking(pid, 300.0)
    o_ship, ship_rids = _make_shipping_order('2026-11-12', '阶段9双扣客户',
                                              [(name, 'C2', '10', 'y')])
    o_load, load_rids = _make_loading_order('2026-11-12', '阶段9双扣客户',
                                             [(name, 'C2', '10', 'y')])
    post_order(SPEC_OUTBOUND, o_ship, operator_id=1, operator_name='测试')
    post_order(SPEC_LOADING, o_load, operator_id=1, operator_name='测试')
    # 两条流水分属不同 biz_type,互不覆盖
    assert len(_ledger(BIZ_OUT, o_ship)) == 1
    assert len(_ledger(BIZ_LOAD, o_load)) == 1
    assert _ledger(BIZ_OUT, o_ship)[0]['uniq_key'] != _ledger(BIZ_LOAD, o_load)[0]['uniq_key']
    qty, _ = _stock_qty(pid)
    assert abs(qty - 280.0) < TOL      # 两次各扣 10(这正是「两个都扣」的口径)


# ══ 组 4 · 红字冲销 ═══════════════════════════════════════════════
def test_group4_reverse_restores_balance():
    """冲销:余额回退、is_reversal=1、正向 uniq_key 仍占着(不能重扣)。"""
    from blueprints.stock_posting import post_order, reverse_order, SPEC_OUTBOUND
    name = '阶段9冲销布'
    pid = _make_product(name, 'D1', base_unit='码')
    _enable_tracking(pid, 400.0)
    oid, rids = _make_shipping_order('2026-11-13', '阶段9冲销客户',
                                      [(name, 'D1', '60', 'y')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    qty, _ = _stock_qty(pid)
    assert abs(qty - 340.0) < TOL

    rev = reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert rev['reversed_count'] == 1
    qty, _ = _stock_qty(pid)
    assert abs(qty - 400.0) < TOL      # 回退到扣减前

    led = _ledger(BIZ_OUT, oid)
    assert len(led) == 2
    assert led[0]['quantity'] == -60.0
    assert led[1]['quantity'] == 60.0
    assert led[1]['is_reversal'] == 1
    assert led[1]['uniq_key'] == f'outbound:{rids[0]}:rev'
    assert abs(led[1]['balance_after'] - 400.0) < TOL


def test_group4_reverse_twice_rejected():
    """重复冲销 → 409(不重复写流水)。"""
    from blueprints.stock_posting import post_order, reverse_order, SPEC_OUTBOUND, PostingError
    name = '阶段9重复冲销布'
    pid = _make_product(name, 'D2', base_unit='码')
    _enable_tracking(pid, 100.0)
    oid, _ = _make_shipping_order('2026-11-13', '阶段9重复冲销客户',
                                  [(name, 'D2', '10', 'y')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    with pytest.raises(PostingError) as e:
        reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert e.value.status == 409
    assert len(_ledger(BIZ_OUT, oid)) == 2


def test_partial_reverse_items_carry_is_reversed():
    """部分冲销(5 冲 1 未冲)→ stock-status 的 items 逐行带 is_reversed。

    2026-12-16:弹框原本把「已冲销行」也算进「已扣减 N 行」,
    诱导用户点必然 409 的确认。根因是 item 没带 is_reversed,前端无法区分。
    此测试锁住新字段:已冲行 True、未冲行 False,且 can_reverse 仍 True。
    """
    from datetime import date as _date
    from blueprints.stock_posting import post_order, get_stock_status, SPEC_OUTBOUND
    from models.inventory import ProductStock, StockLedger

    name_a, name_b = '部分冲销甲', '部分冲销乙'
    pid_a = _make_product(name_a, 'P1')
    pid_b = _make_product(name_b, 'P2')
    _enable_tracking(pid_a, 500.0)
    _enable_tracking(pid_b, 500.0)
    today = _date.today().isoformat()
    oid, rids = _make_shipping_order(
        today, '部分冲销客户',
        [(name_a, 'P1', '10', '码'), (name_b, 'P2', '20', '码')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')

    # 只冲销第 1 行(模拟「整单冲销后又补过账 1 行」的部分状态)。
    # 用正规 create + add_quantity,保持余额与流水一致(A1 全库断言)。
    orig = [r for r in _ledger(BIZ_OUT, oid)
            if not r['is_reversal'] and int(r['record_id']) == rids[0]][0]
    conn = _conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        qty = -float(orig['quantity'])
        cur = ProductStock.get(1, int(orig['product_id']), conn=conn)
        bal = float(cur['quantity']) + qty
        StockLedger.create(
            1, BIZ_OUT, orig['uniq_key'] + ':rev', int(orig['product_id']),
            qty, orig['unit'], order_pk=oid, record_id=int(orig['record_id']),
            raw_quantity=-float(orig['raw_quantity'] or 0),
            raw_unit=orig['raw_unit'] or '', factor=float(orig['factor'] or 1),
            is_reversal=1, posting_id=orig['posting_id'], operator_id=1,
            memo='test partial reverse', occurred_at=today,
            balance_after=bal, conn=conn)
        ProductStock.add_quantity(1, int(orig['product_id']), qty, conn=conn)
        conn.execute('COMMIT')
    finally:
        conn.close()

    st = get_stock_status(oid, spec=SPEC_OUTBOUND)
    by_rid = {int(it['record_id']): it for it in st['items']}
    assert by_rid[rids[0]]['is_reversed'] is True, '已冲行应 is_reversed=True'
    assert by_rid[rids[1]]['is_reversed'] is False, '未冲行应 is_reversed=False'
    assert st['can_reverse'] is True, '还有 1 行未冲 → can_reverse 仍 True'


def test_partial_reverse_only_reverses_remaining_lines():
    """部分冲销后再点冲销 → 只冲剩余行,已冲行不动;全冲平才标批次。

    2026-12-16 用户拍板:6 行里 5 已冲、1 未冲时点「冲销」,
    应只冲那 1 行(逐次冲到全平),而不是重复冲 5 行、也不是整单拒绝。
    """
    from datetime import date as _date
    from blueprints.stock_posting import (
        post_order, reverse_order, get_stock_status, SPEC_OUTBOUND,
    )
    from models.inventory import ProductStock, StockLedger

    name_a, name_b = '逐次冲销甲', '逐次冲销乙'
    pid_a = _make_product(name_a, 'Q1')
    pid_b = _make_product(name_b, 'Q2')
    _enable_tracking(pid_a, 500.0)
    _enable_tracking(pid_b, 500.0)
    today = _date.today().isoformat()
    oid, rids = _make_shipping_order(
        today, '逐次冲销客户',
        [(name_a, 'Q1', '10', '码'), (name_b, 'Q2', '20', '码')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')

    # 第 1 步:手工只冲销第 1 行 → 造出 1 冲 1 未冲的部分状态
    orig = [r for r in _ledger(BIZ_OUT, oid)
            if not r['is_reversal'] and int(r['record_id']) == rids[0]][0]
    conn = _conn()
    try:
        conn.execute('BEGIN IMMEDIATE')
        qty = -float(orig['quantity'])
        cur = ProductStock.get(1, int(orig['product_id']), conn=conn)
        bal = float(cur['quantity']) + qty
        StockLedger.create(
            1, BIZ_OUT, orig['uniq_key'] + ':rev', int(orig['product_id']),
            qty, orig['unit'], order_pk=oid, record_id=int(orig['record_id']),
            raw_quantity=-float(orig['raw_quantity'] or 0),
            raw_unit=orig['raw_unit'] or '', factor=float(orig['factor'] or 1),
            is_reversal=1, posting_id=orig['posting_id'], operator_id=1,
            memo='test step1 partial', occurred_at=today,
            balance_after=bal, conn=conn)
        ProductStock.add_quantity(1, int(orig['product_id']), qty, conn=conn)
        conn.execute('COMMIT')
    finally:
        conn.close()

    rev_count_before = sum(1 for r in _ledger(BIZ_OUT, oid) if r['is_reversal'])
    assert rev_count_before == 1

    # 第 2 步:再点冲销 → 应只冲剩余第 2 行
    result = reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert result['reversed_count'] == 1, '只冲剩余 1 行'
    assert result['all_flat'] is True, '冲完本单 2 行全平'
    led = _ledger(BIZ_OUT, oid)
    rev_keys = [r['uniq_key'] for r in led if r['is_reversal']]
    assert len(rev_keys) == 2
    assert len(set(rev_keys)) == 2, '没有重复冲销第 1 行'
    # 已冲的第 1 行 :rev 还是最初那条,数量/余额未被二次改写
    first_rev = [r for r in led if r['uniq_key'] == orig['uniq_key'] + ':rev'][0]
    assert abs(float(first_rev['quantity']) - qty) < TOL

    # 余额:两行都冲回起始值
    qty_a, _ = _stock_qty(pid_a)
    qty_b, _ = _stock_qty(pid_b)
    assert abs(qty_a - 500.0) < TOL
    assert abs(qty_b - 500.0) < TOL

    # 全冲平 → can_reverse 关闭、批次标 reversed
    st = get_stock_status(oid, spec=SPEC_OUTBOUND)
    assert st['can_reverse'] is False
    assert st['is_reversed'] is True

    # 第 3 步:全冲平后再点 → 409(没有可冲行)
    with pytest.raises(Exception) as e:
        reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert getattr(e.value, 'status', None) == 409


def test_group4_repost_after_reverse_is_blocked():
    """冲销过的行不能再正向扣减(正向 uniq_key 仍被占着)。"""
    from blueprints.stock_posting import post_order, reverse_order, SPEC_OUTBOUND
    name = '阶段9冲销后重扣布'
    pid = _make_product(name, 'D3', base_unit='码')
    _enable_tracking(pid, 100.0)
    oid, _ = _make_shipping_order('2026-11-13', '阶段9冲销后重扣客户',
                                  [(name, 'D3', '10', 'y')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    reverse_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    r = post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert r['posted_count'] == 0
    assert r['already_posted'] is True
    qty, _ = _stock_qty(pid)
    assert abs(qty - 100.0) < TOL      # 余额没再动
    assert len(_ledger(BIZ_OUT, oid)) == 2


# ══ 组 5 · A6 解锁守卫 ═════════════════════════════════════════════
def test_group5_unlock_after_shipping_post_returns_403(client, operator):
    """⭐ 出货扣减后解锁 → 403「请先红字冲销」;冲销后解锁 → 200。"""
    from blueprints.stock_posting import post_order, reverse_order, SPEC_OUTBOUND
    name = '阶段9A6出货布'
    pid = _make_product(name, 'E1', base_unit='码')
    _enable_tracking(pid, 100.0)
    oid, _ = _make_shipping_order('2026-11-14', '阶段9A6客户',
                                  [(name, 'E1', '10', 'y')], locked=True)

    # 还没扣减时 → 可以解锁
    r = client.patch(f'/api/v1/shipping-orders/{oid}',
                     json={'is_locked': False})
    assert r.status_code == 200
    # 锁回去,才能扣减
    r = client.patch(f'/api/v1/shipping-orders/{oid}', json={'is_locked': True})
    assert r.status_code == 200

    post_order(SPEC_OUTBOUND, oid, operator_id=operator, operator_name='测试')
    r = client.patch(f'/api/v1/shipping-orders/{oid}', json={'is_locked': False})
    assert r.status_code == 403
    assert '冲销' in r.get_json()['error']

    reverse_order(SPEC_OUTBOUND, oid, operator_id=operator, operator_name='测试')
    r = client.patch(f'/api/v1/shipping-orders/{oid}', json={'is_locked': False})
    assert r.status_code == 200


def test_group5_unlock_after_loading_post_returns_403(client, operator):
    """⭐ 装柜扣减后解锁 → 403;冲销后解锁 → 200。"""
    from blueprints.stock_posting import post_order, reverse_order, SPEC_LOADING
    name = '阶段9A6装柜布'
    pid = _make_product(name, 'E2', base_unit='码')
    _enable_tracking(pid, 100.0)
    oid, _ = _make_loading_order('2026-11-14', '阶段9A6装柜客户',
                                  [(name, 'E2', '10', 'y')], locked=True)
    post_order(SPEC_LOADING, oid, operator_id=operator, operator_name='测试')
    r = client.patch(f'/api/v1/loading-orders/{oid}', json={'is_locked': False})
    assert r.status_code == 403
    assert '冲销' in r.get_json()['error']
    reverse_order(SPEC_LOADING, oid, operator_id=operator, operator_name='测试')
    r = client.patch(f'/api/v1/loading-orders/{oid}', json={'is_locked': False})
    assert r.status_code == 200


# ══ 组 6 · 负数(超卖 / 账实不符)═══════════════════════════════════
def test_group6_negative_stock_allowed_and_marked(client, operator):
    """⭐ 扣成负数:允许(不阻断),库存页 / 归零页标红,CSV 同值。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    name = '阶段9负数布'
    pid = _make_product(name, 'F1', base_unit='码')
    _enable_tracking(pid, 20.0)
    oid, _ = _make_shipping_order('2026-11-15', '阶段9负数客户',
                                  [(name, 'F1', '50', 'y')])
    r = post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')
    assert r['posted_count'] == 1          # 不阻断
    qty, _ = _stock_qty(pid)
    assert abs(qty - (-30.0)) < TOL

    html = client.get('/stock', follow_redirects=True).get_data(as_text=True)
    assert 'qty.neg' in html               # 库存页有负数标红样式
    zhtml = client.get('/stock-zero', follow_redirects=True).get_data(as_text=True)
    assert 'qty.neg' in zhtml              # 归零页一致

    csv = client.get('/api/v1/stock/export.csv').get_data(as_text=True)
    assert 'F1' in csv
    assert '-30' in csv                    # CSV 原样带负号(不被公式防护误伤)


# ══ 组 7 · 盘点基准算法对负向流水兼容 ════════════════════════════
def test_group7_split_by_as_of_handles_negative_ledger():
    """⭐ A5 期间切分:出货(负向流水)也要算进期间变动,基准余额不含它。"""
    from models.inventory import StockLedger
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    name = '阶段9盘点切分布'
    pid = _make_product(name, 'G1', base_unit='码')
    # 基准:一条 11-01 的 +100(adjust)流水 —— 缓存与流水**一起写**。
    # ⚠️ 不要再手写一条「只有流水、没有缓存」的基准行:
    #    那会让「缓存 == 流水重算」这个**全库级**不变量失衡
    #    (test_stock_posting.py::_assert_a1_consistent 扫整张表 → 别的文件挂)。
    _enable_tracking(pid, 100.0, occurred_at='2026-11-01')

    # 期间:出货 -30(业务日期 11-20)
    oid, _ = _make_shipping_order('2026-11-20', '阶段9切分客户',
                                  [(name, 'G1', '30', 'y')])
    post_order(SPEC_OUTBOUND, oid, operator_id=1, operator_name='测试')

    split = StockLedger.split_by_as_of(1, pid, '2026-11-15 12:00:00')
    assert abs(split['base_qty'] - 100.0) < TOL      # 基准 = 11-01 的 +100
    assert abs(split['period_qty'] - (-30.0)) < TOL   # 期间 = 11-20 的 -30
    assert len(split['period_rows']) == 1
    assert split['period_rows'][0]['quantity'] == -30.0


# ══ 组 8 · D1 余额可见 ═══════════════════════════════════════════
def test_group8_stock_status_carries_balance(client, operator):
    """⭐ 扣减弹框能看到「当前余额 / 本单扣多少 / 扣后余额」。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    name = '阶段9余额可见布'
    pid = _make_product(name, 'H1', base_unit='码')
    _enable_tracking(pid, 500.0)
    oid, _ = _make_shipping_order('2026-11-16', '阶段9余额客户',
                                  [(name, 'H1', '30', 'y')])
    st = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    assert st['success'] is True
    item = st['items'][0]
    assert item['balance'] == 500.0
    assert item['planned_qty'] == -30.0
    assert item['balance_after'] == 470.0
    assert item['balance_unit'] == '码'
    assert item['is_tracking'] == 1

    # 扣减后再查 → 余额已减
    post_order(SPEC_OUTBOUND, oid, operator_id=operator, operator_name='测试')
    st2 = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    it2 = st2['items'][0]
    assert abs(it2['balance'] - 470.0) < TOL
    assert it2['posted_quantity'] == -30.0
    # ⭐ 已扣减的行**不再预估「再扣一次」**:
    #   幂等会挡住重复扣减 → 真实余额不会再变。
    #   若照样算一遍,弹框会显示一个永远达不到的「扣后余额」
    #   (浏览器实测踩到:当前 -99,预估扣后 -199,实际再点余额纹丝不动)。
    assert it2['planned_qty'] is None, '已扣减的行不该再给「将要扣减」的预估'
    assert abs(it2['balance_after'] - it2['balance']) < TOL, \
        '已扣减行的扣后余额应等于当前余额(已经扣完了)'


def test_group8_stock_status_balance_none_when_unmatched(client, operator):
    """匹配不到 SKU 的行 → balance / planned 为 None(前端显示「—」)。"""
    name = '阶段9余额未匹配布'
    oid, _ = _make_shipping_order('2026-11-16', '阶段9余额未匹配客户',
                                  [('阶段9根本没有这个品XYZ', 'ZZZ', '3', 'y')])
    st = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    item = st['items'][0]
    assert item['product_id'] is None
    assert item['planned_qty'] is None
    assert item['balance_after'] is None
    # 2026-12-22:折算失败原因必须带出,否则前端弹框会把这条明细彻底藏起来
    assert item['planned_error'] and '匹配不到商品' in item['planned_error']


def test_group8_planned_error_surfaced_for_no_conversion(client, operator):
    """⭐ 2026-12-22 回归:缺换算规则的行要带 planned_error。

    TD-2026-12-21-012 实测:3 条明细里「日本纸777/700 45支」缺「支→张」
    换算 → planned_qty=null,后端若不返回原因,前端余额表+跳过表都不渲染它,
    用户就只看到 2 条。原因字段是「明细不消失」的前提。
    """
    name = '阶段9缺换算规则布'
    pid = _make_product(name, 'X1', base_unit='张')  # 基本单位=张,「支」无换算
    _enable_tracking(pid, 100.0)
    oid, _ = _make_shipping_order('2026-11-16', '阶段9缺换算客户',
                                  [(name, 'X1', '5', '支')])
    st = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    assert st['success'] is True
    item = st['items'][0]
    assert item['planned_qty'] is None
    assert item['planned_error'], '折算失败必须带原因,不能是 None'
    assert '换算规则' in item['planned_error']

    # 正常行(单位==基本单位)不该有原因
    oid2, _ = _make_shipping_order('2026-11-16', '阶段9正常客户',
                                   [(name, 'X1', '5', '张')])
    st2 = client.get(f'/api/v1/shipping-orders/{oid2}/stock-status').get_json()
    it2 = st2['items'][0]
    assert it2['planned_qty'] == -5.0
    assert it2['planned_error'] is None

    # 已过账的行原因要清掉(它已经入账,不该再显示「折算不了」)
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND
    post_order(SPEC_OUTBOUND, oid2, operator_id=operator, operator_name='测试')
    st3 = client.get(f'/api/v1/shipping-orders/{oid2}/stock-status').get_json()
    assert st3['items'][0]['planned_error'] is None


# ══ 组 10 · 有缺失整单拦截（2026-12-22 用户拍板）═════════════════
# 口径:三页统一 / 整单拦截(一行都不扣) / 历史跳过行一并拦(改对才能过)。
def test_group10_missing_row_blocks_entire_order(client, operator):
    """⭐ 一行缺失 → 整单 409,库存零写入、不建批次、不写 skip。"""
    from blueprints.stock_posting import (
        post_order, get_stock_status, get_stock_status_bulk,
        PostingError, SPEC_OUTBOUND)

    good = '组10正常布'
    bad = '组10缺换算布'
    pid_good = _make_product(good, 'G1', base_unit='码')
    _make_product(bad, 'B1', base_unit='张')  # 「支」无换算
    _enable_tracking(pid_good, 100.0)

    oid, rids = _make_shipping_order('2026-11-16', '组10拦截客户', [
        (good, 'G1', '10', 'y'),      # 正常行
        (bad, 'B1', '5', '支'),       # 缺失行
    ])
    # 状态层:can_post=False,has_blocking_issues=True
    st = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    assert st['can_post'] is False
    assert st['has_blocking_issues'] is True
    assert st['blocking_count'] == 1
    bulk = get_stock_status_bulk([oid], spec=SPEC_OUTBOUND)[oid]
    assert bulk['has_blocking_issues'] is True
    assert bulk['blocking_count'] == 1

    # 后端守卫:整单 409
    with pytest.raises(PostingError) as ei:
        post_order(SPEC_OUTBOUND, oid, operator_id=operator, operator_name='测试')
    assert ei.value.status == 409
    assert '必须先改正' in ei.value.message

    # 零副作用:库存流水/批次/跳过待办都没写
    conn = _conn()
    try:
        assert conn.execute(
            'SELECT COUNT(*) FROM stock_ledger WHERE order_pk=? AND biz_type=?',
            (oid, 'outbound')).fetchone()[0] == 0
        assert conn.execute(
            'SELECT COUNT(*) FROM stock_postings WHERE order_pk=? AND biz_type=?',
            (oid, 'outbound')).fetchone()[0] == 0
        assert conn.execute(
            'SELECT COUNT(*) FROM stock_posting_skips WHERE order_pk=?',
            (oid,)).fetchone()[0] == 0
    finally:
        conn.close()


def test_group10_fixed_data_allows_full_post(client, operator):
    """改对源头(单位)后 → 整单一次全过账,阻断标记消失。"""
    from blueprints.stock_posting import post_order, SPEC_OUTBOUND

    name = '组10改对布'
    pid = _make_product(name, 'F1', base_unit='张')
    _enable_tracking(pid, 100.0)
    oid, _ = _make_shipping_order('2026-11-16', '组10改对客户', [
        (name, 'F1', '5', '支'),  # 先填错单位
    ])
    st = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    assert st['has_blocking_issues'] is True

    # 用户把单位改对:支 → 张
    conn = _conn()
    try:
        conn.execute(
            'UPDATE shipping_records SET unit=? WHERE order_pk=?', ('张', oid))
        conn.commit()
    finally:
        conn.close()

    st2 = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    assert st2['has_blocking_issues'] is False
    assert st2['can_post'] is True
    result = post_order(SPEC_OUTBOUND, oid, operator_id=operator, operator_name='测试')
    assert result['posted_count'] == 1
    assert result['skipped_count'] == 0


def test_group10_missing_all_three_pages(client, operator):
    """三页统一:装柜单同样拦截(出货/装柜共用服务层,入库同 post_order)。"""
    from blueprints.stock_posting import (
        post_order, PostingError, SPEC_LOADING)

    bad = '组10装柜缺换算布'
    _make_product(bad, 'L1', base_unit='张')
    oid, _ = _make_loading_order('2026-11-16', '组10装柜客户', [
        (bad, 'L1', '5', '支'),
    ])
    st = client.get(f'/api/v1/loading-orders/{oid}/stock-status').get_json()
    assert st['has_blocking_issues'] is True
    assert st['can_post'] is False
    with pytest.raises(PostingError) as ei:
        post_order(SPEC_LOADING, oid, operator_id=operator, operator_name='测试')
    assert ei.value.status == 409


def test_group10_first_screen_button_disabled(client, operator):
    """⭐ 首屏渲染:有缺失的出货单,过账按钮 must disabled + title 写明原因。

    光有后端 409 不够 —— 按钮得灰着,用户才不会点了才被拒。
    """
    from datetime import date as date_cls
    bad = '组10首屏缺换算布'
    _make_product(bad, 'S1', base_unit='张')
    oid, _ = _make_shipping_order(date_cls.today().isoformat(), '组10首屏客户', [
        (bad, 'S1', '5', '支'),
    ])
    html = client.get('/shipping-records').get_data(as_text=True)
    # 找到该订单组的过账按钮片段
    idx = html.find(f'openStockPostModal({oid})')
    assert idx > 0, '页面没渲染这张单的过账按钮'
    frag = html[max(0, idx - 400):idx]
    assert 'disabled' in frag, '有缺失时首屏按钮必须禁用'
    assert '缺失' in frag and '必须先改正' in frag, 'title 要写明缺失原因'


def test_group10_static_guard_wiring():
    """静态扫描:三页首屏都读后端 can_post;弹框确认按钮按 has_blocking_issues 禁用。"""
    root = ROOT
    for page in ('shipping-records.html', 'loading-orders.html', 'inbound-records.html'):
        with open(os.path.join(root, 'templates', page), encoding='utf-8') as f:
            src = f.read()
        assert 'sp.can_post' in src, f'{page} 首屏没用后端 can_post'
        assert 'has_blocking_issues' in src, f'{page} 首屏没显示缺失提示'
    with open(os.path.join(root, 'templates', '_stock_posting_modal.html'),
              encoding='utf-8') as f:
        modal = f.read()
    assert 'd.has_blocking_issues' in modal, '弹框没读阻断标记'
    assert 'confirmBtn.disabled = true' in modal, '弹框缺失时没禁用确认按钮'
    assert '!d.can_post && !d.has_blocking_issues' in modal, \
        'openStockPostModal 缺失时应照样弹框(而不能只 toast)'


# ══ 组 9 · 静态扫描 ═══════════════════════════════════════════════
def _code_only(src):
    """去掉注释,只留真正会被执行的代码。

    ⚠️ 不剥注释的话,「注释里写了『绝不用原生 alert()』」这句话本身
       就会被自己的检查命中 —— 自己把自己判死(踩坑点 36 同款)。
    """
    src = re.sub(r'\{#.*?#\}', '', src, flags=re.S)   # Jinja 注释
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)    # 块注释
    src = re.sub(r'^\s*//.*$', '', src, flags=re.M)    # 整行行注释
    return src


def test_group9_no_native_dialogs_in_stock_pages():
    """出货页 / 装柜页 / 扣减弹框:不许出现原生 alert( / confirm( / prompt(。

    ⚠️ 原生弹框在嵌入式浏览器里会**阻塞渲染线程**,整页无响应
       (服务端 API 却一直 200,极易误判成后端挂了)。
    """
    files = [
        os.path.join(ROOT, 'templates', '_stock_posting_modal.html'),
    ]
    for path in files:
        with open(path, encoding='utf-8') as f:
            src = _code_only(f.read())
        for fn in ('alert(', 'confirm(', 'prompt('):
            assert fn not in src, f'{os.path.basename(path)} 出现了原生 {fn}'


def test_group9_three_pages_share_one_modal_template():
    """⭐ 入库 / 出货 / 装柜三页**共用同一个弹框模板**(不复制第二份)。"""
    tpl = os.path.join(ROOT, 'templates', '_stock_posting_modal.html')
    assert os.path.exists(tpl)
    with open(tpl, encoding='utf-8') as f:
        tpl_src = f.read()
    # 弹框里不许再硬拼具体业务的 URL(唯一出口是 _spApi)
    assert "'/api/v1/inbound-orders/'" not in tpl_src
    assert '_spApi(' in tpl_src

    pages = {
        'inbound-records.html': "/api/v1/inbound-orders",
        'shipping-records.html': "/api/v1/shipping-orders",
        'loading-orders.html': "/api/v1/loading-orders",
    }
    for fname, api in pages.items():
        path = os.path.join(ROOT, 'templates', fname)
        with open(path, encoding='utf-8') as f:
            src = f.read()
        assert "{% include '_stock_posting_modal.html' %}" in src, \
            f'{fname} 没共用共享弹框'
        if fname != 'inbound-records.html':
            assert f"apiBase: '{api}'" in src, f'{fname} 没设 STOCK_BIZ.apiBase'


def test_group9_stock_posting_has_single_conversion_path():
    """⭐ 折算逻辑只有一份:convert_to_base_unit 只在服务层调,不重写。"""
    path = os.path.join(ROOT, 'blueprints', 'stock_posting.py')
    with open(path, encoding='utf-8') as f:
        src = f.read()
    # 服务层内部调用(自查)与被调用的折算实现分离:
    #   引擎实现只有 blueprints/inventory_engine.py 一份
    assert 'convert_to_base_unit' in src
    # 不许出现自制的折算正则(那是"第二套算法"的信号)
    assert not re.search(r'yards_per_piece\s*\*|yards_per_piece\s*/', src)
    # 三个 spec 都在注册表里
    assert "biz_type=BIZ_OUTBOUND" in src
    assert "biz_type=BIZ_LOADING" in src


# ══ 组 10 · 内联脚本块不被提前截断(2026-11-21 浏览器实测踩坑)════════
def test_group10_no_literal_script_close_tag_in_inline_blocks():
    """⭐ 所有模板的**内联 <script> 块**里不许出现字面量 `</script`。

    ⚠️ **真实事故(2026-11-21)**:阶段 9 在 `_stock_posting_modal.html` 的 JS 注释里
       写了一行示例 `<script>window.STOCK_BIZ = ...;</script>`。
       HTML 解析器在 script 元素内遇到 `</script>` 就**提前截断整个脚本块**,
       后面的 JS 全部不执行 —— 页面不报错、按钮点了没反应,
       只在控制台留一条 SyntaxError。当时把**出货 / 装柜 / 入库三个页面**的
       过账弹框整块打挂了(5050 生产实例同样中招)。

    判据:按 HTML 语义切脚本元素 —— `<script ...>` 到**第一个** `</script>`;
    若这段 JS 里还含 `</script`,说明有人在块内写了字面量闭合标签 → 必挂。

    (更彻底的全站体检在 `tools/check_inline_script_tags.py`:渲染真实页面
     再对每个内联块跑 node --check,能抓出一切语法错误。)
    """
    tpl_dir = os.path.join(ROOT, 'templates')
    open_re = re.compile(r'<script(?![^>]*\ssrc=)([^>]*)>', re.I)
    close_re = re.compile(r'</script\s*>', re.I)

    hits = []
    for dirpath, _dirs, files in os.walk(tpl_dir):
        for fn in files:
            if not fn.endswith('.html'):
                continue
            path = os.path.join(dirpath, fn)
            with open(path, encoding='utf-8') as f:
                src = f.read()
            pos = 0
            while True:
                m = open_re.search(src, pos)
                if not m:
                    break
                start = m.end()
                c = close_re.search(src, start)
                if not c:
                    break
                block = src[start:c.start()]
                if '</script' in block.lower():
                    line_no = src[:start].count('\n') + 1
                    hits.append(f'{os.path.relpath(path, ROOT)}:{line_no}')
                pos = c.end()
    assert not hits, (
        '内联 <script> 块内出现字面量 </script —— 浏览器会提前截断脚本块,'
        '整块 JS 不执行(功能静默失效)。位置: ' + ', '.join(hits))


def _js_function_body(src, start_idx):
    """从 `start_idx` 起,用花括号配对截出一个 JS 函数体。

    ⚠️ 不能用「往后取 N 个字符」—— 那会扫到**下一个**函数里,
       把人家的 alert( 也算到自己头上(实测踩到:装柜页的 deleteOrder)。
    """
    i = src.find('{', start_idx)
    assert i > 0, '找不到函数体起始花括号'
    depth = 0
    while i < len(src):
        ch = src[i]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return src[start_idx:i + 1]
        i += 1
    raise AssertionError('花括号没配平')


def test_group10_no_native_dialog_in_lock_unlock_path():
    """⭐ 锁定/解锁路径不许出现原生 alert( / confirm( / prompt(。

    ⚠️ **真实事故(2026-11-21 浏览器实测)**:阶段 9 的 A6 守卫让
       「已扣减库存的订单解锁」**必然**返回 403 —— 而两个页面的 toggleLock
       在失败分支用的是原生 `alert()`。原生弹框在嵌入式浏览器里会
       **阻塞渲染线程**,整页彻底无响应(浏览器工具直接 275 秒超时),
       服务端 API 却一切正常 → 极易误判成「后端挂了」。
       现在这条路径改成页内 toast(共享弹框的 `_spToast`)。

    同时要求:失败时把**服务端返回的原文**带到界面
    (A6 守卫的「该订单已扣减库存,请先红字冲销后再解锁」是用户唯一能照着做的信息)。
    """
    for fname in ('shipping-records.html', 'loading-orders.html'):
        path = os.path.join(ROOT, 'templates', fname)
        with open(path, encoding='utf-8') as f:
            src = f.read()
        # 取出 toggleLock 函数体(到下一个顶层 function 定义为止)
        # ⚠️ 两页写法不同:出货页是 `function toggleLock(...)`,
        #    装柜页是 `window.toggleLock = function(...)`
        idx = src.find('function toggleLock')
        if idx < 0:
            idx = src.find('window.toggleLock')
        assert idx > 0, f'{fname} 找不到 toggleLock'
        # ⚠️ 必须先剥注释再查 —— 否则「绝不用原生 alert()」这句注释自己把测试判死
        #    (本文件 group 9 的 _code_only 就是为这个坑准备的)
        body = _code_only(_js_function_body(src, idx))
        for fn in ('alert(', 'confirm(', 'prompt('):
            assert fn not in body, f'{fname} 的 toggleLock 里出现了原生 {fn}'
        # 必须走页内 toast
        assert '_pageToast(' in body, f'{fname} 的 toggleLock 没有走页内 toast'
        # 出货页必须把服务端原文带出来(不能只报「请求失败」)
        if fname == 'shipping-records.html':
            assert "throw new Error('请求失败')" not in body, \
                '出货页 toggleLock 把服务端错误原文吞掉了(只抛「请求失败」)'


def test_group10_shared_modal_has_no_html_tags_in_js_comments():
    """⭐ 共享弹框模板的 JS 注释里不许出现 HTML 标签(尤其 script 标签)。

    上一条是「全仓扫描」,这条是「点名」—— 把阶段 9 踩坑的那个文件钉死,
    注释里想举例也只写 JS 那一行,别带标签。
    """
    path = os.path.join(ROOT, 'templates', '_stock_posting_modal.html')
    with open(path, encoding='utf-8') as f:
        src = f.read()
    open_re = re.compile(r'<script(?![^>]*\ssrc=)([^>]*)>', re.I)
    close_re = re.compile(r'</script\s*>', re.I)
    pos = 0
    while True:
        m = open_re.search(src, pos)
        if not m:
            break
        start = m.end()
        c = close_re.search(src, start)
        if not c:
            break
        block = src[start:c.start()]
        assert '<script' not in block.lower(), (
            '弹框模板的 JS 块里出现了 <script 字面量 —— HTML 解析器会提前截断')
        pos = c.end()


# ══ 组 11 · 9.6b/D4 跨单重叠只读提示 ═══════════════════════════
def test_group11_cross_doc_hint_hits_loading_order(client, operator):
    """出货单 —— 同仓同 SKU 的装柜单被揪出来,且对方未扣 → 弱提示。"""
    name = '阶段9跨单提示布'
    spec = 'H1'
    pid = _make_product(name, spec, base_unit='码')
    # 装柜单:同仓、日期相差 2 天、同 SKU
    _make_loading_order('2026-11-15', '跨单客户甲',
                        [(name, spec, '20', 'y')])
    # 出货单(本单):日期 11-17,在 ±7 天窗口内
    oid, _ = _make_shipping_order('2026-11-17', '跨单客户乙',
                                  [(name, spec, '30', 'y')])
    st = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()
    assert st['success'] is True
    hint = st['cross_doc_hint']
    assert hint['enabled'] is True
    assert hint['other_label'] == '装柜单'
    assert hint['sku_count'] == 1
    assert len(hint['docs']) == 1
    doc = hint['docs'][0]
    assert doc['already_posted'] is False
    assert doc['posted_count'] == 0
    assert any(it['product_id'] == pid and it['posted'] is False
               for it in doc['items'])


def test_group11_cross_doc_hint_strong_when_other_posted(client, operator):
    """对方装柜单已经扣过 → 强提示(already_posted=True)。"""
    from blueprints.stock_posting import post_order, SPEC_LOADING
    name = '阶段9跨单重复布'
    spec = 'H1'
    _make_product(name, spec, base_unit='码')
    lod, _ = _make_loading_order('2026-11-15', '跨单客户丙',
                                 [(name, spec, '15', 'y')])
    post_order(SPEC_LOADING, lod, operator_id=operator, operator_name='测试')
    soid, _ = _make_shipping_order('2026-11-16', '跨单客户丁',
                                   [(name, spec, '25', 'y')])
    hint = client.get(
        f'/api/v1/shipping-orders/{soid}/stock-status').get_json()['cross_doc_hint']
    assert hint['docs'], '应命中已扣的装柜单'
    assert hint['docs'][0]['already_posted'] is True
    assert hint['docs'][0]['posted_count'] >= 1


def test_group11_cross_doc_hint_respects_warehouse_and_date(client, operator):
    """跨仓 / 超窗口的单据不该混进来。"""
    name = '阶段9跨单隔离布'
    spec = 'H1'
    _make_product(name, spec, base_unit='码')
    _make_loading_order('2026-11-15', '异仓客户', [(name, spec, '10', 'y')],
                        warehouse_id=2)
    _make_loading_order('2026-09-01', '超期客户', [(name, spec, '10', 'y')],
                        warehouse_id=1)
    oid, _ = _make_shipping_order('2026-11-17', '本单客户',
                                  [(name, spec, '10', 'y')], warehouse_id=1)
    hint = client.get(f'/api/v1/shipping-orders/{oid}/stock-status').get_json()['cross_doc_hint']
    assert hint['docs'] == [], '异仓 + 超期的单不该出现在提示里'


def test_group11_cross_doc_hint_disabled_for_inbound(client, operator):
    """入库单不做跨单提示(入库不是出库,不存在重复扣的问题)。"""
    from blueprints.stock_posting import find_cross_doc_hint, SPEC_INBOUND
    hint = find_cross_doc_hint(SPEC_INBOUND, {'id': 1, 'warehouse_id': 1, 'date': '2026-11-17'},
                               [1], None, None)
    assert hint['enabled'] is False


def test_group11_cross_doc_hint_is_readonly(client, operator):
    """提示查询前后,流水行数不变(纯只读,不写库)。"""
    name = '阶段9跨单只读布'
    spec = 'H1'
    _make_product(name, spec, base_unit='码')
    _make_loading_order('2026-11-16', '只读客户甲', [(name, spec, '10', 'y')])
    oid, _ = _make_shipping_order('2026-11-17', '只读客户乙',
                                  [(name, spec, '10', 'y')])
    before = len(_ledger('outbound', oid))
    client.get(f'/api/v1/shipping-orders/{oid}/stock-status')
    assert len(_ledger('outbound', oid)) == before == 0, '查状态不该写任何流水'


def test_group11_shared_modal_renders_cross_hint():
    """共享弹框里确实渲染了 cross_doc_hint 块(静态钉死)。"""
    path = os.path.join(ROOT, 'templates', '_stock_posting_modal.html')
    with open(path, encoding='utf-8') as f:
        src = f.read()
    assert 'cross_doc_hint' in src
    assert 'sp-block-cross' in src
    assert '可能重复扣减' in src
