# -*- coding: utf-8 -*-
"""过账后补充订单图与订单备注 —— 回归测试。

覆盖设计文档 docs/superpowers/specs/2026-12-02-过账后补充订单图与备注-design.md。

⚠️ 测试跑在 worklog_test.db(conftest 从生产库复制一份),不碰生产数据。
⚠️ 排查失败必须**串行**跑 pytest —— 并发跑会抢同一个 worklog_test.db。
"""
import os
import sqlite3
import sys
from datetime import datetime

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import fake_png_stream  # noqa: E402

# biz -> (订单表, 明细表, URL 前缀, 对手方列名)
BIZ = {
    'inbound':  ('inbound_orders',       'inbound_records',       'inbound-orders',  'supplier'),
    'outbound': ('shipping_orders',      'shipping_records',      'shipping-orders', 'customer'),
    'loading':  ('loading_orders',       'loading_order_records', 'loading-orders',  'customer'),
}

_SEQ = [0]

# ⚠️ 三张订单表 + 三张明细表的 created_at 都是 NOT NULL 且**无默认值**,
#   不显式给会直接 IntegrityError(同款见 tests/test_stock_outbound.py 的 datetime('now','localtime'))。
_NOW = datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _conn():
    from models import get_db
    return get_db()


def _make_product(name, spec='', base_unit='码'):
    """建一个 product 行,返回 product_id。

    ⚠️ 故意关掉外键检查再插:生产库 product 表带一条悬空外键
    (weight_category_id → product_weight_categories),而那张表全代码库不存在,
    `PRAGMA foreign_keys=ON` 下 INSERT 直接报 no such table。
    同款注释见 tests/test_stock_posting.py。
    """
    from models import DB_PATH
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys = OFF')
        _SEQ[0] += 1
        conn.execute(
            'INSERT INTO product (product_code, product_name, category_id, specification, '
            'base_unit, status, created_at, updated_at) '
            "VALUES (?, ?, 1, ?, ?, 1, datetime('now','localtime'), datetime('now','localtime'))",
            (f'TP{_SEQ[0]:06d}', name, spec, base_unit))
        pid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        conn.commit()
        return pid
    finally:
        conn.close()


def _make_order(biz, date_str, party, lines, locked=True):
    """建一张订单 + 明细行。lines = [(品名, 规格, 数量, 单位), ...]

    列名按实际表结构动态取(PRAGMA table_info),避免三页各写一份 INSERT。
    """
    tbl, rec, _prefix, party_col = BIZ[biz]
    conn = _conn()
    try:
        cols = {r[1] for r in conn.execute(f'PRAGMA table_info({tbl})')}
        vals = {'date': date_str, party_col: party, 'order_num': 1,
                'is_locked': 1 if locked else 0, 'warehouse_id': 1,
                'img_cols': 3, 'order_note': '', 'doc_number': '',
                'created_at': _NOW}
        use = [c for c in vals if c in cols]
        sql = f"INSERT INTO {tbl} ({', '.join(use)}) VALUES ({', '.join('?' * len(use))})"
        cur = conn.execute(sql, [vals[c] for c in use])
        oid = int(cur.lastrowid)
        rcols = {r[1] for r in conn.execute(f'PRAGMA table_info({rec})')}
        rvals = {'order_pk': oid, 'product_name': '', 'specification': '',
                 'quantity': '', 'unit': '', 'remark': '', 'sort_order': 0,
                 'created_at': _NOW}
        ruse = [c for c in ('order_pk', 'product_name', 'specification', 'quantity',
                            'unit', 'remark', 'created_at', 'sort_order') if c in rcols]
        rids = []
        for i, (name, spec, qty, unit) in enumerate(lines, start=1):
            rvals.update(product_name=name, specification=spec, quantity=str(qty),
                         unit=unit, sort_order=i)
            rsql = f"INSERT INTO {rec} ({', '.join(ruse)}) VALUES ({', '.join('?' * len(ruse))})"
            rids.append(int(conn.execute(rsql, [rvals[c] for c in ruse]).lastrowid))
        conn.commit()
        return oid, rids
    finally:
        conn.close()


def _post(client, biz, oid):
    """调真实过账端点,返回响应 JSON。"""
    _tbl, _rec, prefix, _party = BIZ[biz]
    r = client.post(f'/api/v1/{prefix}/{oid}/post')
    assert r.status_code == 200, r.get_data(as_text=True)
    data = r.get_json()
    assert data['success'] is True, data
    assert data['posted_count'] >= 1, data
    return data


@pytest.fixture(autouse=True)
def _isolate_upload_dirs(tmp_path, monkeypatch):
    """把上传落盘根目录全部指向临时目录。

    否则测试会真写进项目根的 upload/<月>/ 和 E:\\BAK\\upload\\<月>\\
    (backup_to_ebak 会同步一份)—— 那是用户的备份目录,且 upload 受
    「只增不删」铁律保护,测试没法自己清理。每跑一次全量就多一批垃圾文件。
    """
    from blueprints import _helpers as helpers
    from blueprints import upload as upload_bp

    tmp_root = tmp_path / 'upload_root'
    tmp_ebak = tmp_path / 'ebak'
    for d in (tmp_root, tmp_ebak):
        d.mkdir(parents=True, exist_ok=True)

    # helpers.BASE_DIR 在 get_upload_dir() 函数调用时读模块全局 → monkeypatch 生效。
    # 2026-12-13 路径收敛后 upload.py 不再有 BASE_DIR，改读 UPLOAD_ROOT
    # （from models._paths），故隔离目标同步改为 UPLOAD_ROOT → 隔离 upload/ 子目录。
    monkeypatch.setattr(helpers, 'BASE_DIR', str(tmp_root))
    monkeypatch.setattr(helpers, 'EBAK_UPLOAD_ROOT', str(tmp_ebak))
    monkeypatch.setattr(upload_bp, 'UPLOAD_ROOT', str(tmp_root / 'upload'))


@pytest.fixture
def operator(client):
    """造一个文员并给 client 挂上登录态(改账类 API 需要 current_operator)。"""
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES (?, ?, 1, datetime('now','localtime'))", ('过账后编辑测试员', '文员'))
        conn.commit()
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
    return sid


def _posted_order(client, biz, tag):
    """造一张「已过账 + 锁定」的订单,返回 (order_id, record_ids, product_id)。"""
    name = f'{tag}测试布'
    pid = _make_product(name, 'A1', base_unit='码')
    oid, rids = _make_order(biz, '2026-12-02', f'{tag}对手方', [(name, 'A1', 10, 'y')])
    _post(client, biz, oid)
    return oid, rids, pid


# ── 判据 1 · 已过账 + 锁定 → 订单头备注放行 ──────────────────────
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_posted_order_allows_order_note(client, operator, biz):
    oid, _rids, pid = _posted_order(client, biz, f'备注放行-{biz}')
    _tbl, _rec, prefix, _party = BIZ[biz]

    # ⭐ Global Constraint 1:改订单头备注**完全不进过账路径**,账务影响必须为 0。
    #   2026-12-07 评审:以前这条路径没有任何账务断言 —— 而它正是将来最可能被
    #   「顺手放宽」的分支(比如有人给 PATCH 挂「顺手重算/补记」逻辑)。
    before = _stock_snapshot(pid)

    r = client.patch(f'/api/v1/{prefix}/{oid}', json={'order_note': '过账后补的订单备注'})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['order_note'] == '过账后补的订单备注'

    assert _stock_snapshot(pid) == before, '改订单头备注动了库存表 —— 账务影响必须为 0'


# ── 判据 2 · 未过账 + 锁定 → 订单头备注仍冻结（回归护栏）─────────
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_locked_but_not_posted_still_blocks_order_note(client, operator, biz):
    name = f'未过账-{biz}测试布'
    _make_product(name, 'A1', base_unit='码')
    oid, _rids = _make_order(biz, '2026-12-02', f'未过账-{biz}对手方',
                             [(name, 'A1', 10, 'y')])
    _tbl, _rec, prefix, _party = BIZ[biz]

    r = client.patch(f'/api/v1/{prefix}/{oid}', json={'order_note': '不该写进去'})
    assert r.status_code == 403, r.get_data(as_text=True)
    assert '锁定' in r.get_json()['error']


# ── 判据 6 · 已过账 + 锁定 → 单据编号(doc_number)放行 ─────────────
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_posted_order_allows_doc_number(client, operator, biz):
    oid, _rids, pid = _posted_order(client, biz, f'单据编号-{biz}')
    _tbl, _rec, prefix, _party = BIZ[biz]

    # ⭐ Global Constraint 1:改单据编号同样不进过账路径,账务影响必须为 0。
    #   2026-12-07 评审:与 order_note 同款 —— 以前这条路径没有任何账务断言。
    before = _stock_snapshot(pid)

    r = client.patch(f'/api/v1/{prefix}/{oid}', json={'doc_number': 'TD-20261202-001'})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()['doc_number'] == 'TD-20261202-001'

    assert _stock_snapshot(pid) == before, '改单据编号动了库存表 —— 账务影响必须为 0'


# ── 护栏 · 单据编号在「锁定但未过账」时仍必须 403 ─────────────────
# 与 test_locked_but_not_posted_still_blocks_order_note 同款:doc_number 的
# 冻结侧分支若被「顺手清理」掉(误以为它跟 order_note 一样该放行),
# 没人测就会一路绿灯放行 —— 未过账的单也去改单据编号。
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_locked_but_not_posted_still_blocks_doc_number(client, operator, biz):
    name = f'未过账单据编号-{biz}测试布'
    _make_product(name, 'A1', base_unit='码')
    # ⚠️ 对手方名必须与别的用例不同 —— 新建库 DDL 里 shipping_orders 带
    #    UNIQUE(date, customer, order_num)(models/_init.py),而夹具的 order_num 恒为 1,
    #    撞名会直接 IntegrityError。生产库与新建库 DDL 可能已漂移,所以**不管哪张表有,
    #    一律用唯一对手方名最省事**。
    oid, _rids = _make_order(biz, '2026-12-02', f'未过账单据编号-{biz}对手方',
                             [(name, 'A1', 10, 'y')])
    _tbl, _rec, prefix, _party = BIZ[biz]

    r = client.patch(f'/api/v1/{prefix}/{oid}', json={'doc_number': 'TD-不该写进去'})
    assert r.status_code == 403, r.get_data(as_text=True)
    assert '锁定' in r.get_json()['error']


# ── 护栏 · 复合分支(备注 + 客户/供应商(+日期))过账后仍必须 403 ────
# ⚠️ 这条守的是设计文档 §4.2 的不变量:「后端不依赖前端自觉」。
#   复合分支与被放行的单字段分支隔着几十行、且**共用 'order_note' 这个 key** ——
#   将来有人调换分支顺序、或把复合分支里的 is_locked 检查删掉,
#   就会**静默放开**过账单上的日期/客户/供应商改动(账实不符);
#   而且因为前端(Task 5)在过账态只发 {order_note},这条路径在页面上根本看不出来。
#
# 三页的复合形状不同(不能照抄):
#   出货 order_note + customer + date / 入库 order_note + supplier + date / 装柜 order_note + customer
COMPOSITE_PAYLOAD = {
    'inbound':  {'order_note': '复合分支应被拒', 'supplier': '新供应商', 'date': '2026-12-03'},
    'outbound': {'order_note': '复合分支应被拒', 'customer': '新客户', 'date': '2026-12-03'},
    'loading':  {'order_note': '复合分支应被拒', 'customer': '新客户'},
}


@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_posted_order_still_blocks_composite_edit(client, operator, biz):
    tag = f'复合冻结-{biz}'
    oid, _rids, _pid = _posted_order(client, biz, tag)
    tbl, _rec, prefix, party_col = BIZ[biz]

    r = client.patch(f'/api/v1/{prefix}/{oid}', json=COMPOSITE_PAYLOAD[biz])
    assert r.status_code == 403, r.get_data(as_text=True)
    # 文案必须是**复合分支**的「订单已锁定，无法修改」——
    # 单字段分支的文案是「…无法修改备注」/「…无法修改单据编号」,据此能区分命中了哪个分支
    assert r.get_json()['error'] == '订单已锁定，无法修改'

    # 再验一次「数据真的没动」—— 403 之外,账实一致才是判据
    conn = _conn()
    try:
        row = conn.execute(
            f'SELECT date, {party_col} FROM {tbl} WHERE id = ?', (oid,)).fetchone()
    finally:
        conn.close()
    assert row['date'] == '2026-12-02', '日期被改了 —— 复合分支没冻住'
    assert row[party_col] == f'{tag}对手方', '对手方被改了 —— 复合分支没冻住'


# ── 判据 3 · 已过账 + 锁定 → 订单级图放行 ────────────────────────
# biz -> 订单级图片表(三张表的订单外键列都叫 order_pk:出货/入库/装柜一致,
# 已用 PRAGMA table_info 核过,别照抄成 id)
IMG_TBL = {
    'inbound':  'inbound_images',
    'outbound': 'shipping_images',
    'loading':  'loading_order_images',
}


def _stock_snapshot(pid):
    """读「账务侧」当前值 —— 用来证明放行动作对库存的影响为 0(Global Constraint 1)。

    返回 (stock_ledger 行数, stock_ledger SUM(quantity),
           stock_postings 行数, stock_posting_skips 行数,
           product_stock 该 SKU 的 quantity)。

    ⚠️ 四张表全查:Global Constraint 1 点名了 stock_ledger / stock_postings /
    product_stock,外加 stock_posting_skips(过账跳过清单)——
    2026-12-07 评审指出 docstring 写「四张表」而 SQL 只覆盖三张,已把 skips 补进 SQL,
    让「四张表全查」这句话是真的。漏一张这个断言就不 airtight。
    ⚠️ product_stock 按 (product_id, warehouse_id) 过滤 —— schema 是
    UNIQUE(warehouse_id, product_id),多仓落地后不加 warehouse_id 会悄悄变弱。

    ⚠️⚠️ **三个放行用例(order_note / doc_number / 订单级图)都必须前后各调一次** ——
    2026-12-07 评审指出:以前只有「补图」那条路径有账务断言,note / doc_number
    两条**完全没有**。而那两条正是将来最可能被「顺手放宽」的分支。
    """
    conn = _conn()
    try:
        n, total = conn.execute(
            'SELECT COUNT(*), COALESCE(SUM(quantity), 0) FROM stock_ledger').fetchone()
        postings = conn.execute('SELECT COUNT(*) FROM stock_postings').fetchone()[0]
        skips = conn.execute('SELECT COUNT(*) FROM stock_posting_skips').fetchone()[0]
        row = conn.execute(
            'SELECT quantity FROM product_stock '
            'WHERE product_id = ? AND warehouse_id = 1', (pid,)).fetchone()
    finally:
        conn.close()
    return (int(n), float(total), int(postings), int(skips),
            (float(row['quantity']) if row else None))


@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_posted_order_allows_order_image(client, operator, biz):
    oid, _rids, pid = _posted_order(client, biz, f'订单图放行-{biz}')
    _tbl, _rec, prefix, _party = BIZ[biz]

    before = _stock_snapshot(pid)
    conn = _conn()
    try:
        imgs_before = conn.execute(
            f'SELECT COUNT(*) FROM {IMG_TBL[biz]} WHERE order_pk = ?', (oid,)).fetchone()[0]
    finally:
        conn.close()

    data = {'image': (fake_png_stream(), 'order.png')}
    r = client.post(f'/api/v1/{prefix}/{oid}/images',
                    data=data, content_type='multipart/form-data')
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json().get('image_id'), '响应应带回 image_id —— 只看 201 证明不了图真的落库'

    conn = _conn()
    try:
        imgs_after = conn.execute(
            f'SELECT COUNT(*) FROM {IMG_TBL[biz]} WHERE order_pk = ?', (oid,)).fetchone()[0]
    finally:
        conn.close()
    assert imgs_after == imgs_before + 1, '订单级图片应真的多出一行'

    # ⭐ Global Constraint 1:补图**完全不进过账路径**,账务影响必须为 0。
    #   补图是最容易违反它的地方(将来有人给上传端点挂「顺手同步」逻辑),
    #   所以这里前后对比钉死。
    assert _stock_snapshot(pid) == before, '补图动了库存表 —— 账务影响必须为 0'


# ── 判据 4 · 未过账 + 锁定 → 订单级图仍冻结（回归护栏）──────────
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_locked_but_not_posted_still_blocks_order_image(client, operator, biz):
    name = f'未过账图-{biz}测试布'
    _make_product(name, 'A1', base_unit='码')
    # ⚠️ 对手方名必须与别的用例不同 —— 新建库 DDL 里 shipping_orders 带
    #    UNIQUE(date, customer, order_num)(models/_init.py),而夹具的 order_num 恒为 1;
    #    与上面 order_note 护栏用例同用 '未过账对手方' 会直接 IntegrityError。
    #    生产库与新建库 DDL 可能已漂移,所以**不管哪张表有,一律用唯一对手方名最省事**。
    oid, _rids = _make_order(biz, '2026-12-02', f'未过账图-{biz}对手方',
                             [(name, 'A1', 10, 'y')])
    _tbl, _rec, prefix, _party = BIZ[biz]

    data = {'image': (fake_png_stream(), 'order.png')}
    r = client.post(f'/api/v1/{prefix}/{oid}/images',
                    data=data, content_type='multipart/form-data')
    assert r.status_code == 403, r.get_data(as_text=True)
    # 文案也得断言 —— 否则端点哪天因为别的原因(鉴权/上游新增校验)返回 403,
    # 这条护栏会**绿着但什么都没守住**。
    assert '锁定' in r.get_json()['error']


# ── 判据 5 · 批量状态接口暴露 has_live_posting ─────────────────────
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_bulk_status_exposes_has_live_posting(client, operator, biz):
    """前端靠这个字段决定按钮显隐,必须与单笔 has_live_posting() 同口径。"""
    from blueprints.stock_posting import (get_stock_status_bulk, has_live_posting,
                                          SPEC_INBOUND, SPEC_OUTBOUND, SPEC_LOADING)

    oid, _rids, _pid = _posted_order(client, biz, f'批量状态-{biz}')

    spec = {'inbound': SPEC_INBOUND, 'outbound': SPEC_OUTBOUND, 'loading': SPEC_LOADING}[biz]
    bulk = get_stock_status_bulk([oid], spec)
    assert oid in bulk, '批量接口应返回该订单的状态'

    # 前端判据 = 批量接口的字段 = 单笔判据
    assert bulk[oid]['has_live_posting'] is True
    assert bulk[oid]['can_reverse'] is True          # 两者同值
    assert has_live_posting(biz, oid) is True

    # 未过账的订单 → False
    name = f'批量未过账-{biz}测试布'
    _make_product(name, 'A1', base_unit='码')
    # ⚠️ 对手方名必须唯一(理由同上:order_num 恒为 1 + 可能存在的 UNIQUE(date, customer, order_num))
    oid2, _r2 = _make_order(biz, '2026-12-02', f'批量未过账-{biz}对手方',
                            [(name, 'A1', 10, 'y')])
    bulk2 = get_stock_status_bulk([oid2], spec)
    assert bulk2[oid2]['has_live_posting'] is False


# ── 护栏 · **单笔** get_stock_status() 也必须暴露 has_live_posting ──────
# ⚠️ 2026-12-07 评审:前端 `refreshStockBadges()` 调的是**单笔** stock-status 端点,
#   而单笔返回字典以前只有 can_reverse、没有 has_live_posting → 过账/冲销后
#   group 根节点的 data-posted 永远不刷新(过账后 📝/📷 一直藏着、冲销后一直亮着)。
#   这条钉住「单笔也有这个字段,且三态取值正确」。
#
# ⚠️ 判据必须与 has_live_posting() / 批量版逐条同值 —— **不许拿 can_reverse 顶替**
#   (Global Constraint 2 + 批量版 docstring 明令禁止)。
@pytest.mark.parametrize('biz', ['inbound', 'outbound', 'loading'])
def test_single_status_exposes_has_live_posting(client, operator, biz):
    from blueprints.stock_posting import (get_stock_status, has_live_posting,
                                          SPEC_INBOUND, SPEC_OUTBOUND, SPEC_LOADING)
    spec = {'inbound': SPEC_INBOUND, 'outbound': SPEC_OUTBOUND, 'loading': SPEC_LOADING}[biz]
    _tbl, _rec, prefix, _party = BIZ[biz]

    # ① 未过账 → False
    name = f'单笔未过账-{biz}测试布'
    _make_product(name, 'A1', base_unit='码')
    oid_np, _r = _make_order(biz, '2026-12-02', f'单笔未过账-{biz}对手方',
                             [(name, 'A1', 10, 'y')])
    st = get_stock_status(oid_np, spec)
    assert 'has_live_posting' in st, '单笔 get_stock_status() 缺 has_live_posting —— 前端无法回写 data-posted'
    assert st['has_live_posting'] is False
    assert st['has_live_posting'] == has_live_posting(biz, oid_np)

    # ② 已过账 → True
    oid, _rids, _pid = _posted_order(client, biz, f'单笔已过账-{biz}')
    st = get_stock_status(oid, spec)
    assert st['has_live_posting'] is True
    assert st['has_live_posting'] == has_live_posting(biz, oid)

    # ③ 冲销后 → False(正向流水还在,但每一条都有对应的 :rev)
    r = client.post(f'/api/v1/{prefix}/{oid}/reverse')
    assert r.status_code == 200, r.get_data(as_text=True)
    st = get_stock_status(oid, spec)
    assert st['has_live_posting'] is False, '冲销后 has_live_posting 必须回落为 False'
    assert st['has_live_posting'] == has_live_posting(biz, oid)
    # 与批量版同值(前端两条路径不能分叉)
    from blueprints.stock_posting import get_stock_status_bulk
    assert get_stock_status_bulk([oid], spec)[oid]['has_live_posting'] is False
